# Phase 2 local shutdown implementation report

Date: 26 November 2026. Status: local implementation and verification complete; production rollout requires separate approval.

## A. Outcome and boundaries

DoubleTick processing and storage, bot automation, call-derived leads and automated routing are disabled by default. Guards cover API dispatch, direct service methods, admin mutations, mutating management commands, task producers and queued task execution. Authenticated disabled webhooks acknowledge without parsing their payload or writing feature records. Historical tables, models, apps and migrations remain intact.

Call ingestion still stores incoming, outgoing, missed and rejected calls, normalizes timestamps and SIM values, deduplicates batches, returns item acknowledgements, updates device synchronization state and health, links contacts, and processes missed-call follow-ups. Website leads remain independent. Internal reminders, notifications, WebSocket broadcasts, call analytics, dashboards, exports, master locations, authentication and monitoring remain available.

Only local source files and isolated test/build artifacts were changed. No deployment, SSH, production environment changes, production service restart, provider subscription change, queue purge, Redis flush, historical cleanup, commit or push was performed. The existing dirty SuperCall submodule and unrelated monitoring/authentication/permission edits were preserved.

## B. Changed files and entry points

Paths are relative to the repository root. Every implementation file is listed below; pre-existing unrelated changes are excluded.

| File | Relevant entry point | Reason |
| --- | --- | --- |
| `apps/analytics/services.py` | AnalyticsService.get_lead_analytics | Return the existing zero/empty funnel contract without querying leads. |
| `apps/bots/admin.py` | All registered feature ModelAdmins | Disable add/change/delete and actions; guard save/delete hooks. Bot custom actions and option inline also guarded. |
| `apps/bots/management/commands/rebuild_bot_sessions_from_doubletick.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/bots/management/commands/test_bot_flow.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/bots/services.py` | DoubleTickOutboundService, DynamicLocationService, BotEngine | Guard service methods including private database/outbound helpers before execution. DoubleTick also guards _activity, send_lead_notification and webhook processing; optional routing status sync is conditional. |
| `apps/bots/views.py` | All feature APIView/ViewSet classes | Apply authentication-first policy gate to CRUD and custom actions; DoubleTickWebhookView separately returns authenticated HTTP 200 before parsing. |
| `apps/calllogs/filters.py` | CallLogFilter.filter_lead_status | Ignore obsolete lead status filtering when disabled. |
| `apps/calllogs/serializers.py` | CallLogSerializer; CallLogListSerializer get_lead_id/get_lead_status | Return explicit nulls without dereferencing historical leads. |
| `apps/calllogs/test_task_safety.py` | TaskSafetyTests | Explicit feature opt-in for existing send tests; disabled queued work now succeeds without changing its historical queued record. |
| `apps/calllogs/tests.py` | CallLogRoutingEnqueueTests | Explicitly enable call leads for existing routing opt-in tests. |
| `apps/calllogs/views.py` | DeviceSyncView.post; CallLogViewSet.get_queryset | Skip lead stage and routing publication; isolate optional lead failures in a savepoint; preserve ingestion response; omit lead join when disabled. |
| `apps/callrouting/admin.py` | All registered feature ModelAdmins | Disable add/change/delete and actions; guard save/delete hooks. Bot custom actions and option inline also guarded. |
| `apps/callrouting/management/commands/backfill_call_routing.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/callrouting/provider.py` | DoubleTickTemplateProvider | Guard service methods including private database/outbound helpers before execution. DoubleTick also guards _activity, send_lead_notification and webhook processing; optional routing status sync is conditional. |
| `apps/callrouting/queue.py` | enqueue_call_log_routing; _enqueue callback | Check effective policy before query/publication and again after commit. |
| `apps/callrouting/services.py` | RoutingService | Guard service methods including private database/outbound helpers before execution. DoubleTick also guards _activity, send_lead_notification and webhook processing; optional routing status sync is conditional. |
| `apps/callrouting/tasks.py` | process_call_log_routing; send_routing_whatsapp_message; _provider_conversation; _send_enabled | Return disabled before lookup/lock/retry; guard provider record creation; skip disabled WhatsApp substage. |
| `apps/callrouting/views.py` | All feature APIView/ViewSet classes | Apply authentication-first policy gate to CRUD and custom actions; DoubleTickWebhookView separately returns authenticated HTTP 200 before parsing. |
| `apps/callrouting/whatsapp.py` | RoutingTemplateDataBuilder, RoutingWhatsAppService, RoutingWhatsAppWebhookService | Guard service methods including private database/outbound helpers before execution. DoubleTick also guards _activity, send_lead_notification and webhook processing; optional routing status sync is conditional. |
| `apps/common/feature_flags.py` | effective feature policy functions | Centralize flag defaults and parent dependencies. |
| `apps/common/retired_features.py` | require_feature; DisabledFeatureAPIMixin; DisabledFeatureAdminMixin | Stop direct services before work, preserve authentication, provide empty list/410 responses and read-only admin. |
| `apps/common/test_shutdown.py` | ShutdownTests, 18 tests | Regression coverage for disabled paths, SQL absence, API contracts, historical rows, exports and failure isolation. |
| `apps/contacts/models.py` | Contact.save | Keep call-contact linking; skip historical lead updates. |
| `apps/dashboard/services/branches.py` | DashboardBranchService._calculate | Ignore lead-source joins so new calls remain visible. |
| `apps/dashboard/services/cache.py` | make_cache_key | Include lead policy in cache identity so disabled deployments do not reuse old lead-dependent summaries. |
| `apps/dashboard/services/querysets.py` | build_dashboard_querysets | Use an unevaluated empty lead queryset; ignore obsolete direct/manual lead_source restrictions on calls. |
| `apps/dashboard/services/statistics.py` | refresh_branch; aggregate_for_branches | Avoid lead counts and return zero even when stored statistics contain historical lead totals. |
| `apps/dashboard/signals.py` | clear_dashboard_cache_on_lead_write | Ignore disabled feature signals; core cache invalidation remains active. |
| `apps/doubletick/admin.py` | All registered feature ModelAdmins | Disable add/change/delete and actions; guard save/delete hooks. Bot custom actions and option inline also guarded. |
| `apps/doubletick/assignment.py` | assign_lead_to_user_or_device | Guard direct assignment. |
| `apps/doubletick/channel_setup.py` | setup_default_channels | Guard configuration creation. |
| `apps/doubletick/management/commands/backfill_doubletick_duplicates.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/backfill_doubletick_unmatched_leads.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/backfill_doubletick_visibility.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/dedupe_doubletick_customers.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/fix_raw_area_generic_messages.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/reprocess_doubletick_location_matches.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/reprocess_doubletick_location_priority.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/reprocess_doubletick_logs.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/reset_doubletick_runtime_data.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/management/commands/setup_doubletick_channels.py` | Command.handle | Raise CommandError before query, mutation or external execution while disabled. |
| `apps/doubletick/services.py` | CRMLocationMatchEngine, DoubleTickWebhookClassifier, PendingConversationService, GreetingAutomationService, AutoLocationRequestService, AreaMatchingService, DoubleTickLocationPriorityService, DoubleTickConversationService, LeadQualificationService, LeadDistributionService, LeadClaimService, DoubleTickChatService, DoubleTickReplyService | Guard service methods including private database/outbound helpers before execution. DoubleTick also guards _activity, send_lead_notification and webhook processing; optional routing status sync is conditional. |
| `apps/doubletick/views.py` | All feature APIView/ViewSet classes | Apply authentication-first policy gate to CRUD and custom actions; DoubleTickWebhookView separately returns authenticated HTTP 200 before parsing. |
| `apps/leadmanagement/admin.py` | All registered feature ModelAdmins | Disable add/change/delete and actions; guard save/delete hooks. Bot custom actions and option inline also guarded. |
| `apps/leadmanagement/views.py` | All feature APIView/ViewSet classes | Apply authentication-first policy gate to CRUD and custom actions; DoubleTickWebhookView separately returns authenticated HTTP 200 before parsing. |
| `apps/locations/apps.py` | LocationsConfig.ready | Remove DoubleTick senders from the core location cache signal registry. |
| `apps/locations/services/fuzzy_matcher.py` | build_location_candidates | Build core matching candidates from master locations and branches, without CRM areas/aliases. |
| `apps/notifications/services.py` | NotificationService.send_push | Reject retired doubletick_lead producer before notification logging or FCM; preserve alert/reminder types including website leads. |
| `areamanagercrm/src/modules/analytics/api.js` | analyticsAPI | Remove stale lead analytics endpoint wrapper; no retired routes/navigation were found in this client. |
| `config/retired_features.env.example` | six environment assignments | Provide the exact disabled rollout configuration without editing credentials or deployment environments. |
| `config/settings/base.py` | environment-backed settings | Add three parent switches defaulting to false; retain existing false defaults for routing, routing WhatsApp and auto reply. |
| `config/settings/test_shutdown.py` | isolated test settings | In-memory database/cache/channels/broker; disabled policies; no deployment settings or .env import. |
| `config/shutdown_test_runner.py` | main; blocked | Block network connections before Django loads and run isolated checks/tests. |
| `frontend/src/layouts/components/Sidebar.jsx` | Sidebar navItems | Remove routing, call leads, DoubleTick and bot navigation. |
| `frontend/src/modules/analytics/api.js` | analyticsAPI | Remove stale lead analytics endpoint wrapper. |
| `frontend/src/modules/calllogs/pages/CallLogList.jsx` | CallLogList | Remove retired lead form imports, state and rendering. |
| `frontend/src/modules/dashboard/pages/DashboardHome.jsx` | DashboardHome | Remove lead-source filter controls, request parameter and effect dependency. |
| `frontend/src/routes/index.jsx` | AppRoutes | Remove retired lazy imports and routes; catch-all redirects old deep links to dashboard. |
| `PHASE_2_SHUTDOWN_REPORT.md` | Implementation report | Record verification, compatibility, rollout and future cleanup prerequisites. |

## C. Feature policies

All six environment flags default to `False` in deployment settings. Environment parsing uses the existing `django-environ` convention. Runtime code uses settings-backed policy functions, so tests can override settings without reading environment variables throughout the application.

| Switch | Effective dependency |
| --- | --- |
| ENABLE_DOUBLETICK | Its own switch |
| ENABLE_BOT_AUTOMATION | DoubleTick AND bot switch |
| ENABLE_LEAD_MANAGEMENT | Its own switch; only call-derived/manual call leads |
| ENABLE_CALL_ROUTING | Call-lead management AND routing switch |
| ENABLE_CALL_ROUTING_WHATSAPP | Routing AND DoubleTick AND WhatsApp switch AND CALL_ROUTING_DRY_RUN=False |
| DOUBLETICK_AUTO_REPLY_ENABLED | Bot automation AND auto-reply switch |

Use all six explicit false assignments in `config/retired_features.env.example` during rollout. Existing local routing overrides were not edited; false parent defaults still prevent execution. Website-lead submissions and notifications and internal missed-call reminders do not depend on these switches. Re-enabling one dependent switch alone cannot bypass its parent. Core location matching intentionally no longer consumes DoubleTick area/alias training data, even if a feature is later re-enabled.

## D. Deprecated tables and blocked write paths

The following names come from the retained Django model metadata. API gates precede feature queryset evaluation; service decorators precede queries, writes and HTTP; admin hooks and command handles are guarded. Direct database credentials, arbitrary SQL and raw ORM use from a privileged shell are not restricted by application feature flags. Existing foreign-key deletion semantics are retained; this phase introduces no database triggers or constraints.

| Table | Write protection |
| --- | --- |
| `doubletick_channels` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_customers` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_lead_areas` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_area_aliases` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_lead_area_branches` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_conversations` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_leads` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_messages` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_team_member_mappings` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_lead_visibilities` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_distribution_audits` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_lead_assignments` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_activities` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_lead_activities` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `doubletick_webhook_logs` | DoubleTick API/webhook gate; direct conversation, lead, activity, location, assignment and messaging service guards; setup/reprocess/backfill/reset command and admin guards. Bot and routing writers also require their parent policies. |
| `bots` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_flows` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_nodes` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_node_options` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_transitions` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_triggers` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_sessions` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_session_variables` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_execution_logs` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_message_templates` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_data_sources` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_integrations` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_api_call_logs` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_sheet_sync_logs` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_handover_rules` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `bot_fallback_rules` | Bot API/simulator gate; BotEngine and outbound service method guards; admin/inline/actions and rebuild/test command guards. |
| `lead_management` | Sync creation skipped; manual and Android sync APIs gated; Contact.save skips lead update; admin mutations blocked. |
| `callrouting_rules` | Publication and on_commit checks; early successful task no-op; RoutingService, WhatsApp service/provider gates; API, admin and backfill guards. |
| `callrouting_requests` | Publication and on_commit checks; early successful task no-op; RoutingService, WhatsApp service/provider gates; API, admin and backfill guards. |
| `callrouting_candidates` | Publication and on_commit checks; early successful task no-op; RoutingService, WhatsApp service/provider gates; API, admin and backfill guards. |
| `callrouting_attempts` | Publication and on_commit checks; early successful task no-op; RoutingService, WhatsApp service/provider gates; API, admin and backfill guards. |
| `callrouting_events` | Publication and on_commit checks; early successful task no-op; RoutingService, WhatsApp service/provider gates; API, admin and backfill guards. |
| `callrouting_whatsapp_messages` | Publication and on_commit checks; early successful task no-op; RoutingService, WhatsApp service/provider gates; API, admin and backfill guards. |

`notifications` remains shared and intact. The DoubleTick-specific notification path returns false before storing a notification; core alerts and website notifications are unchanged. Seeded DoubleTick channel configuration from existing migrations remains present: tests compare pre/post snapshots rather than incorrectly assuming all retained tables start empty.

## E. API and Android compatibility

- `/api/v1/calllogs/sync/` retains its 201 response structure and item acknowledgements. Disabled lead management returns `leads_created: 0`. Duplicate calls remain duplicates. Optional enabled lead-stage failures roll back only that savepoint; routing publication failures are logged without rejecting call ingestion.
- `/api/v1/doubletick/webhook` and `/api/v1/doubletick/webhook/` still accept the existing secret header/query authentication. A valid secret returns 200 `{"status":"disabled"}` even for malformed JSON, without parsing or storing it. Invalid/missing secret remains 403. URLs are unchanged.
- Authenticated, authorized retired list endpoints return 200 `{"count":0,"next":null,"previous":null,"results":[]}`. The existing `all=true` convention returns `[]`. Mobile `available`, `mine` and `claimed` queues return the empty page contract.
- Retired mutations, detail views, metrics and other actions return 410 `{"status":"disabled","detail":"This feature is disabled."}`. No request claims to have saved a lead/message. Existing authentication and view-level permissions still run first, so unauthorized requests retain 401/403 behavior. Android lead sync still requires device authentication.
- Nullable call-list `lead_id` and `lead_status` remain in responses. Disabled `lead_status` and dashboard `lead_source=direct/manual` filters do not hide calls. Dashboard lead totals and lead analytics return zeros without lead-table SQL.
- Web routes/navigation no longer load retired modules or their polling. Website-lead routes remain. Existing retired web deep links fall through to the dashboard.
- SuperCall was inspected, not edited or built. Its call-sync response does not require `leads_created`; nullable lead fields remain compatible. DoubleTick repository list code accepts empty `count/results`; mutation 410 is a failed Result, not false success. The current error mapper displays a generic “Network error (410)” on old detail/action screens, so users may still manually retry. No retry loop was added, and server-side work stops immediately. Physical production APK verification remains a rollout check.

Future APK work: remove LeadList/LeadDetail and DoubleTick list/detail routes in `navigation/NavGraph.kt`, their navigation/menu items and dashboard lead-count fetching; remove the corresponding repositories/API calls and any lead sync worker plumbing; remove retired notification deep links and `openLead`/mark-read behavior in `MainActivity.kt`. Keep call sync workers, call acknowledgements and internal missed-call reminder deep links. Old notifications may still open retired screens until that APK change; they will receive explicit disabled responses.

## F. Executed verification

Final backend command (through the offline runner):

```powershell
venv\Scripts\python.exe -m config.shutdown_test_runner test apps.common.test_shutdown apps.calllogs.tests apps.calllogs.test_task_safety apps.webLead.tests apps.notifications.tests apps.dashboard.tests --noinput --verbosity 1
```

82 tests: 80 passed, 2 skipped, 0 failures/errors. The skipped tests are simultaneous WhatsApp/reminder claim tests requiring `has_select_for_update`; SQLite cannot prove PostgreSQL row-lock behavior. The task-safety suite explicitly enables retired features where it tests old send safety; shutdown-specific tests keep them disabled except targeted failure-isolation and parent-policy cases.

18 new regression tests exercise policy dependencies; four call types, dedup and acknowledgements; unchanged historical records; webhook authentication/malformed JSON; all feature viewsets' CRUD and custom actions; direct guarded service methods (over 100 calls); admin/custom action blocking; all 13 mutating command handles; queued-task no-op without retries; on_commit recheck; contact linking; null serializers and ignored lead filters; dashboards and analytics without retired SQL; master location independence; retired notification suppression; optional lead/routing failure isolation; and actual local Excel generation. Existing suites verify SLA/callback detection, internal reminders, authenticated device scoping, website lead submission/routing, notification/WebSocket branch broadcasts and dashboard observability.

External HTTP is mocked in boundary tests and socket connections are blocked before Django setup by the test runner. Tests use in-memory SQLite, locmem cache, in-memory channels and a memory Celery broker/backend. Production data, Redis and external services were not used. Deliberate failure-isolation tests emit expected tracebacks in logs while returning successful call acknowledgements.

Additional checks:

- Django `check`: no issues (0 silenced).
- `makemigrations --check --dry-run`: no changes detected; no migration written.
- `git diff --check`: passed.
- `npm.cmd run build` in `frontend`: passed (Vite 7.3.1).
- `npm.cmd run build` in `areamanagercrm`: passed (Vite 8.0.14).
- Both builds warn about stale Browserslist data; area-manager build also reports plugin timing. Dependencies were not upgraded.

Initial regression runs exposed a missing `transaction` import and fixture/profile assumptions (required SIM slot, device sync field name, device-only permissions, seeded channels and observability middleware). These were corrected before the final passing run. No unresolved local test failure remains. Full legacy DoubleTick/bot enabled-mode suites, PostgreSQL concurrency tests, browser UI interaction and physical APK/provider integration were not run; live provider retry behavior has not been claimed as verified.

## G. Remaining dependencies before table removal

Models, app registration, migration history and relationships deliberately remain. Feature views/serializers, service modules, admin pages and read-only audit/export commands still import or may read historical models when explicitly accessed outside blocked APIs. Read-only admin browsing is allowed. Core dashboard/analytics/contacts modules still import LeadManagement; empty querysets and conditional execution avoid SQL in disabled core paths, but imports must be removed before removing that app/model. Dashboard retains a guarded LeadManagement signal registration. CallLog retains the reverse lead relationship; disabled serializers/querysets/filters do not traverse it. Stored dashboard total_leads columns remain but read as zero under the disabled policy.

Routing tasks retain names, model imports and implementation for safe queue draining. They cannot be removed until every producer and old queued delivery is retired. FKs across DoubleTick, bots, routing, calls, contacts, users, devices and master locations still participate in Django deletion collection and schema state. Raw ORM access and hard-deletion cascades outside these guarded feature entry points remain possible under existing administrative privileges. Avoid historical parent-record hard deletes during the retention period.

Core location candidate building and signal registration no longer import DoubleTick models. Inactive frontend source modules/API wrappers remain on disk, but their retired routes are absent; remove those source trees in a later cleanup after rollback requirements expire. SuperCall retains its existing retired feature screens and repositories pending a separate APK release.

## H. Manual production rollout — not executed

1. Review this diff alongside the preserved unrelated user changes. Approve the exact release artifact and deployment window. Obtain a verified database backup with a tested restore procedure and preserve the current web/worker/frontend release plus environment configuration. Record baseline row counts/write rates for every table above, active device counts, sync success/latency, reminder delivery, queue backlog and core dashboard totals.
2. In staging, use the same PostgreSQL/Redis/Celery topology and test the old APK call-sync flow. Run the two row-lock tests there with mocks. Use a provider-approved test webhook/replay to confirm that HTTP 200 stops retries for each subscribed event; verify both URL variants and secret validation. Confirm no feature writes or outbound sends. Do not infer provider retry semantics solely from the local HTTP test.
3. Inventory every app web process, worker, beat/scheduler and other producer that can load this repository. Leave independent external bot services untouched. Record active, reserved, scheduled and retrying task IDs/names across all shared workers, plus routing messages marked queued/sending/ambiguous. Capture provider message identifiers for in-flight sends without exposing credentials.
4. Disable this application's DoubleTick webhook subscriptions and upstream automation in the provider console during the approved window, preserving screenshots/configuration for rollback. Coordinate with the provider/account owner for exact console controls. Keep the server's authenticated 200 sink deployed for delayed delivery. Do not cancel unrelated provider subscriptions or staff workflows.
5. Configure all six explicit false flags on every web/worker/scheduler environment. Verify parsed effective policies on each process generation; do not merely remove API keys. Keep shared brokers, queues, Redis DBs, task routes and core schedules intact.
6. Deploy the reviewed backend and frontend artifacts in a coordinated web/worker rollout. Quiesce retired producers before allowing a mixed old/new worker period. Let already active old tasks complete and reconcile external sends; do not kill workers to cancel individual jobs. Use the normal graceful process replacement procedure and confirm no old-code process remains. There is no new database migration for this change.
7. Keep the retired Celery task names registered. Reserved, delayed, scheduled and retrying deliveries should execute under new code and acknowledge as `{"status":"disabled"}` without lookup, retry or mutation. Do not purge shared queues or flush Redis. Inspect the queue inventory again until no old process or old implementation can handle retired tasks. Preserve core scheduled work.
8. Reconcile sends already executing at the cutover using provider delivery records and captured message IDs. A timeout or missing local status is not proof a message was unsent. Do not resend ambiguous messages automatically. Historical queued/sending rows intentionally remain unchanged by disabled no-op tasks; record reconciliation separately and obtain approval before changing historical state.
9. Verify authenticated incoming/outgoing/missed/rejected sync, duplicate replay and acknowledgement fields with an existing APK. Verify device heartbeat/health, JWT/device auth, contact linking, missed-call SLA and actual callbacks, reminder delivery, notifications/presence, website submissions, call dashboards/exports and master location lookup. Verify disabled authenticated lists/actions/webhooks and invalid-secret behavior.
10. Monitor writes to each retired table with database audit/statement statistics or approved read-only monitoring, alongside core error rates, latency, queue depth and CPU/storage growth. Counts alone cannot detect updates, so include INSERT/UPDATE/DELETE observation. Expect zero new retired writes after the old process/task drain; investigate any writer rather than deleting its output. Do not flush caches: dashboard keys include policy state.
11. Rollback if core ingestion or preserved functionality regresses: restore the previous reviewed release and its matching configuration through a coordinated graceful rollout. Treat re-enabling integrations as a separate explicit decision because it may replay webhooks or send queued messages. Restore provider subscriptions only after queue/message reconciliation and duplicate controls are verified. Schema/data rollback is unnecessary for this phase; use the backup only under the separate recovery procedure if an unrelated incident demands it.

## I. Future cleanup proposal — not implemented

After an agreed observation/retention period, inventory residual consumers, provider subscriptions, old APK populations, task deliveries, admin/report dependencies and database foreign keys. Archive historical records with counts/checksums and verify restoration. Remove remaining source imports, reverse-relation accesses, old screens and producer code first; deploy that compatibility phase with tables retained and verify zero reads/writes.

Prepare a separately reviewed migration graph from actual FK metadata. Remove runtime child tables (bot variables/logs/options/transitions/sessions, DoubleTick activities/messages/visibility/assignment/distribution logs, routing events/candidates/attempts/WhatsApp rows) before their referenced parents, explicitly breaking cycles such as conversation/current-lead references. Remove call-derived leads only after CallLog/contact and export/admin dependencies are gone. Remove configuration tables last; preserve master locations, branches, devices, contacts, calls, website leads, shared notifications and core task infrastructure. Remove apps from INSTALLED_APPS only after migration ordering/state permits it. Never rewrite old migrations.

Test the proposed migrations against a restored production-sized staging snapshot, including locks, duration, FK behavior, rollback/restore and disk-space effects. Plan physical space reclamation separately; dropping old data and reclaiming disk have different operational risks. Obtain fresh approval for destructive migrations/table removal and any storage maintenance. No cleanup migration, destructive SQL or database cleanup was created or executed here.
