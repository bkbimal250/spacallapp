"""Shutdown contract tests. Run through config.shutdown_test_runner only."""
import importlib
import inspect
from datetime import timedelta
from unittest.mock import patch

from django.apps import apps
from django.contrib import admin
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from apps.accounts.models import User
from apps.branches.models import Branch
from apps.calllogs.models import CallLog
from apps.contacts.models import Contact
from apps.devices.models import Device
from apps.leadmanagement.models import LeadManagement
from apps.common import feature_flags as flags
from apps.common.retired_features import FeatureDisabled

RETIRED = ('doubletick', 'bots', 'leadmanagement', 'callrouting')


class ShutdownTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(email='shutdown@example.com', password='test', full_name='Shutdown')
        self.branch = Branch.objects.create(spa_name='Shutdown', code='SHUT', city='Pune', state='MH', postal_code=411001)
        self.device = Device.objects.create(branch=self.branch, device_id='SHUT-DEVICE', secret_key='test-secret', is_registered=True, android_id='shutdown')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.models = [m for a in RETIRED for m in apps.get_app_config(a).get_models()]

    def assert_no_retired_sql(self, queries):
        tables = [m._meta.db_table.lower() for m in self.models]
        for query in queries:
            self.assertFalse(any('"'+table+'"' in query['sql'].lower() for table in tables), query['sql'])

    def test_defaults_and_parent_dependencies(self):
        for policy in [flags.doubletick_enabled, flags.bot_automation_enabled, flags.lead_management_enabled, flags.call_routing_enabled, flags.routing_whatsapp_enabled, flags.doubletick_auto_reply_enabled]:
            self.assertFalse(policy())
        with override_settings(ENABLE_BOT_AUTOMATION=True, ENABLE_CALL_ROUTING=True, ENABLE_CALL_ROUTING_WHATSAPP=True, DOUBLETICK_AUTO_REPLY_ENABLED=True):
            self.assertFalse(flags.bot_automation_enabled())
            self.assertFalse(flags.call_routing_enabled())
            self.assertFalse(flags.routing_whatsapp_enabled())
            self.assertFalse(flags.doubletick_auto_reply_enabled())

    def sync(self, payload):
        client = APIClient()
        return client.post('/api/v1/calllogs/sync/', payload, format='json', HTTP_X_DEVICE_ID=self.device.device_id, HTTP_X_DEVICE_SECRET=self.device.secret_key)

    @patch('apps.callrouting.tasks.process_call_log_routing.apply_async')
    @patch('apps.calllogs.tasks.send_missed_call_reminder.apply_async')
    def test_batch_sync_all_call_types_dedup_and_acknowledgements(self, reminder, routing):
        before = {model: list(model.objects.values()) for model in self.models}
        payload = [dict(phone_number='987654321'+str(i), call_type=kind, duration=10 if kind in ('incoming','outgoing') else 0, sim_slot=i%2, call_time_ms=int((timezone.now()-timedelta(minutes=1)).timestamp()*1000), call_hash='shutdown-'+kind) for i,kind in enumerate(('incoming','outgoing','missed','rejected'))]
        with CaptureQueriesContext(connection) as queries:
            first = self.sync(payload)
            second = self.sync(payload)
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 201, second.data)
        self.assertEqual(first.data['created_count'], 4)
        self.assertEqual(first.data['leads_created'], 0)
        self.assertEqual(second.data['created_count'], 0)
        self.assertEqual(second.data['duplicate_skipped'], 4)
        self.assertEqual(len(first.data['items']), 4)
        self.assertEqual(CallLog.objects.count(), 4)
        self.device.refresh_from_db()
        self.assertIsNotNone(self.device.last_sync)
        self.assert_no_retired_sql(queries)
        routing.assert_not_called()
        for model in self.models:
            self.assertEqual(list(model.objects.values()), before[model], model._meta.label)

    def test_webhook_valid_invalid_and_malformed_payload_never_queries(self):
        client = APIClient()
        with self.assertNumQueries(0), patch('urllib.request.urlopen') as http:
            for path in ('/api/v1/doubletick/webhook', '/api/v1/doubletick/webhook/'):
                response = client.post(path, data='{broken', content_type='application/json', HTTP_X_DOUBLETICK_SECRET='shutdown-test-secret')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.data, {'status':'disabled'})
                invalid = client.post(path, data='{broken', content_type='application/json', HTTP_X_DOUBLETICK_SECRET='wrong')
                self.assertEqual(invalid.status_code, 403)
            http.assert_not_called()

    def test_all_api_viewsets_block_mutation_and_return_empty_lists(self):
        from rest_framework.viewsets import ViewSetMixin
        factory = APIRequestFactory()
        from rest_framework.test import force_authenticate
        with self.assertNumQueries(0):
            for app in RETIRED:
                module = importlib.import_module(f'apps.{app}.views')
                for name, cls in inspect.getmembers(module, inspect.isclass):
                    if cls.__module__ != module.__name__ or not issubclass(cls, ViewSetMixin):
                        continue
                    for action in ('list','create','update','partial_update','destroy'):
                        if not hasattr(cls, action): continue
                        method = {'list':'get','create':'post','update':'put','partial_update':'patch','destroy':'delete'}[action]
                        request = getattr(factory, method)('/', {}, format='json')
                        force_authenticate(request, user=self.device if name == "LeadsSyncView" else self.user, token=self.device if name == "LeadsSyncView" else None)
                        result = cls.as_view({method:action})(request, pk='missing')
                        self.assertEqual(result.status_code, 200 if action=='list' else 410, (name, action, result.data))

    def test_all_custom_actions_block_before_queries(self):
        from rest_framework.viewsets import ViewSetMixin
        from rest_framework.test import force_authenticate
        factory = APIRequestFactory()
        with self.assertNumQueries(0):
            for app in RETIRED:
                module=importlib.import_module(f'apps.{app}.views')
                for name, cls in inspect.getmembers(module, inspect.isclass):
                    if cls.__module__!=module.__name__ or not issubclass(cls,ViewSetMixin):continue
                    for action in cls.get_extra_actions():
                        for method,handler in action.mapping.items():
                            request=getattr(factory,method)('/',{},format='json');force_authenticate(request,user=self.user)
                            result=cls.as_view({method:handler})(request,pk='missing')
                            expected=200 if method=='get' and handler in ('available','mine','claimed') else 410
                            self.assertEqual(result.status_code,expected,(name,handler,result.data))

    def test_authentication_still_required(self):
        client=APIClient()
        for url in ('/api/v1/doubletick/leads/','/api/v1/bots/bots/','/api/v1/leadmanagement/','/api/v1/callrouting/requests/'):
            result=client.post(url,{},format='json')
            self.assertIn(result.status_code,(401,403),url)

    def test_direct_service_methods_cannot_bypass_policy(self):
        # Every decorated callable is invoked with no usable arguments: the guard
        # must run before signature-dependent business work, SQL or HTTP.
        count=0
        with self.assertNumQueries(0),patch('urllib.request.urlopen') as http:
            for module_name in ('doubletick.services','bots.services','callrouting.services','callrouting.whatsapp','callrouting.provider','doubletick.assignment','doubletick.channel_setup'):
                module=importlib.import_module('apps.'+module_name)
                for name,item in vars(module).items():
                    if inspect.isclass(item) and item.__module__==module.__name__:
                        functions=[getattr(item,n) for n in vars(item) if callable(getattr(item,n)) and hasattr(getattr(item,n),'feature_policy')]
                    elif inspect.isfunction(item) and item.__module__==module.__name__ and hasattr(item,'feature_policy'):
                        functions=[item]
                    else:continue
                    for function in functions:
                        with self.assertRaises(FeatureDisabled,msg=str(function)):function()
                        count+=1
            http.assert_not_called()
        self.assertGreater(count,100)

    def test_queued_tasks_noop_without_lookup_retry_or_publish(self):
        from apps.callrouting.tasks import process_call_log_routing,send_routing_whatsapp_message
        with self.assertNumQueries(0):
            for task in (process_call_log_routing,send_routing_whatsapp_message):
                with patch.object(task,'retry') as retry,patch.object(task,'apply_async') as publish:
                    self.assertEqual(task.run('missing'),{'status':'disabled'})
                    retry.assert_not_called();publish.assert_not_called()

    def test_publication_callback_rechecks_policy(self):
        from apps.callrouting.queue import enqueue_call_log_routing
        with self.assertNumQueries(0),patch('apps.callrouting.tasks.process_call_log_routing.apply_async') as publish:
            self.assertEqual(enqueue_call_log_routing(['missing']),0)
            with self.captureOnCommitCallbacks(execute=False) as callbacks:
                with override_settings(ENABLE_LEAD_MANAGEMENT=True,ENABLE_CALL_ROUTING=True):
                    self.assertEqual(enqueue_call_log_routing(['missing']),1)
            for callback in callbacks:callback()
            publish.assert_not_called()

    def test_admin_is_read_only_and_actions_cannot_mutate(self):
        request=APIRequestFactory().get('/admin/');request.user=self.user
        from django.core.exceptions import PermissionDenied
        with self.assertNumQueries(0):
            for model in self.models:
                model_admin=admin.site._registry.get(model)
                if not model_admin:continue
                self.assertFalse(model_admin.has_add_permission(request))
                self.assertFalse(model_admin.has_change_permission(request))
                self.assertFalse(model_admin.has_delete_permission(request))
                self.assertEqual(model_admin.get_actions(request),{})
                with self.assertRaises(PermissionDenied):model_admin.save_model(request,None,None,False)
                with self.assertRaises(PermissionDenied):model_admin.delete_queryset(request,None)
            from apps.bots.models import Bot,BotFlow
            for model,actions in [(Bot,('activate','deactivate','clone_bot')),(BotFlow,('publish',))]:
                for action in actions:
                    with self.assertRaises(PermissionDenied):getattr(admin.site._registry[model],action)(request,None)

    def test_mutating_command_handles_stop_before_any_work(self):
        names={'doubletick':['reprocess_doubletick_logs','backfill_doubletick_unmatched_leads','backfill_doubletick_visibility','backfill_doubletick_duplicates','reprocess_doubletick_location_matches','reprocess_doubletick_location_priority','fix_raw_area_generic_messages','dedupe_doubletick_customers','setup_doubletick_channels','reset_doubletick_runtime_data'],'bots':['rebuild_bot_sessions_from_doubletick','test_bot_flow'],'callrouting':['backfill_call_routing']}
        with self.assertNumQueries(0),patch('urllib.request.urlopen') as http:
            for app,commands in names.items():
                for name in commands:
                    command=importlib.import_module(f'apps.{app}.management.commands.{name}').Command()
                    with self.assertRaises(CommandError,msg=name):command.handle()
            http.assert_not_called()

    def call(self):
        return CallLog.objects.create(branch=self.branch,device=self.device,phone_number='9876543210',call_type='incoming',duration=30,sim_slot=0,call_time=timezone.now(),call_hash='historical')

    def test_contact_links_call_without_touching_historical_lead(self):
        call=self.call();lead=LeadManagement.objects.create(calllog=call,branch=self.branch,status='interested',remarks='preserve')
        before=LeadManagement.objects.values().get(pk=lead.pk)
        with CaptureQueriesContext(connection) as queries:
            contact=Contact.objects.create(name='Caller',phone_number='9876543210')
        self.assert_no_retired_sql(queries)
        call.refresh_from_db();self.assertEqual(call.contact_id,contact.pk)
        self.assertEqual(LeadManagement.objects.values().get(pk=lead.pk),before)

    def test_core_list_serializers_filters_dashboard_analytics_no_lead_sql(self):
        from apps.calllogs.serializers import CallLogListSerializer,CallLogSerializer
        from apps.calllogs.filters import CallLogFilter
        from apps.dashboard.services.querysets import build_dashboard_querysets
        from apps.dashboard.services.summary import DashboardSummaryService
        from apps.dashboard.services.branches import DashboardBranchService
        from apps.analytics.services import AnalyticsService
        call=self.call()
        with CaptureQueriesContext(connection) as queries:
            for serializer in (CallLogListSerializer,CallLogSerializer):
                data=serializer(CallLog.objects.get(pk=call.pk)).data
                self.assertIsNone(data['lead_status']);self.assertIsNone(data['lead_id'])
            self.assertEqual(CallLogFilter({'lead_status':'interested'},queryset=CallLog.objects.all()).qs.count(),1)
            for source in ('direct','manual'):
                params={'lead_source':source}
                self.assertEqual(build_dashboard_querysets(self.user,params)['calls'].count(),1)
                self.assertEqual(DashboardSummaryService.get(self.user,params,use_cache=False)['total_leads'],0)
                DashboardBranchService.get(self.user,params,use_cache=False)
            data=AnalyticsService.get_lead_analytics(None,timezone.now()-timedelta(days=1),timezone.now())
            self.assertEqual(data['funnel']['Total Leads'],0)
        self.assert_no_retired_sql(queries)

    def test_locations_do_not_read_doubletick_tables(self):
        from apps.locations.services.fuzzy_matcher import build_location_candidates,clear_location_candidate_cache
        clear_location_candidate_cache()
        with CaptureQueriesContext(connection) as queries:build_location_candidates()
        self.assert_no_retired_sql(queries)

    def test_retired_notification_returns_before_creating_log(self):
        from apps.notifications.services import NotificationService
        with self.assertNumQueries(0):
            self.assertFalse(NotificationService.send_push(recipient=self.device,title='Disabled',notification_type='doubletick_lead'))

    @override_settings(ENABLE_LEAD_MANAGEMENT=True)
    @patch('apps.leadmanagement.models.LeadManagement.objects.bulk_create',side_effect=RuntimeError('optional failure'))
    def test_optional_lead_failure_does_not_fail_call_sync(self,create):
        result=self.sync([dict(phone_number='9876543210',call_type='incoming',duration=1,sim_slot=0,call_time_ms=int(timezone.now().timestamp()*1000),call_hash='optional-failure')])
        create.assert_called_once()
        self.assertEqual(result.status_code,201,result.data)
        self.assertEqual(result.data['leads_created'],0)
        self.assertTrue(CallLog.objects.filter(call_hash='optional-failure').exists())

    def test_call_analytics_and_excel_export_have_no_lead_dependency(self):
        import tempfile
        from pathlib import Path
        import openpyxl
        self.call()
        with tempfile.TemporaryDirectory() as directory, override_settings(MEDIA_ROOT=directory, MEDIA_URL='/media/'):
            with CaptureQueriesContext(connection) as queries:
                for url in ('/api/v1/analytics/overview/', '/api/v1/analytics/calls/', '/api/v1/analytics/peak-hours/', '/api/v1/calllogs/'):
                    result = self.client.get(url)
                    self.assertEqual(result.status_code, 200, (url, result.data))
                result = self.client.post('/api/v1/exports/generate/', {'type': 'call_logs'}, format='json')
                self.assertEqual(result.status_code, 201, result.data)
            self.assert_no_retired_sql(queries)
            files = list(Path(directory).rglob('*.xlsx'))
            self.assertEqual(len(files), 1)
            book = openpyxl.load_workbook(files[0], read_only=True)
            try:
                rows = list(book.active.values)
                self.assertEqual(len(rows), 2)
                self.assertIn('9876543210', [str(value) for value in rows[1]])
            finally:
                book.close()

    @override_settings(ENABLE_LEAD_MANAGEMENT=True, ENABLE_CALL_ROUTING=True)
    @patch('apps.callrouting.queue.enqueue_call_log_routing', side_effect=RuntimeError('routing unavailable'))
    def test_optional_routing_failure_does_not_fail_ingestion(self, publish):
        result=self.sync([dict(phone_number='9876543210',call_type='outgoing',duration=1,sim_slot=1,call_time_ms=int(timezone.now().timestamp()*1000),call_hash='routing-failure')])
        publish.assert_called_once()
        self.assertEqual(result.status_code,201,result.data)
        self.assertTrue(CallLog.objects.filter(call_hash='routing-failure').exists())
