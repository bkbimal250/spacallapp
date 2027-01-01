from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as utc
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

from django.contrib.auth import get_user_model
from django.db import connection, connections, IntegrityError, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.utils.dateparse import parse_datetime
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from apps.branches.models import Branch
from apps.devices.models import Device
from apps.locations.models import Area, City, State

from .models import COUNT_FIELDS, DailyFeedback, FeedbackEdit


BASE = "/api/v1/cmfeedback/"


class CMFeedbackTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        state = State.objects.create(name="Gujarat", country="India")
        city = City.objects.create(state=state, name="Ahmedabad")
        cls.area = Area.objects.create(city=city, name="Navrangpura")
        cls.branch = cls.make_branch("Main", "MAIN", location_area=cls.area)
        cls.other = cls.make_branch("Other", "OTHER", location_area=cls.area)
        User = get_user_model()
        cls.manager = User.objects.create_user(
            email="manager@example.com", full_name="Manager", role="spa_manager", branch=cls.branch
        )
        cls.peer = User.objects.create_user(
            email="peer@example.com", full_name="Peer", role="spa_manager", branch=cls.branch
        )
        cls.admin = User.objects.create_user(email="admin@example.com", full_name="Admin", role="admin")
        cls.area_manager = User.objects.create_user(
            email="area@example.com", full_name="Area Manager", role="area_manager"
        )
        cls.area_manager.area_branches.add(cls.other)
        cls.device = Device.objects.create(
            branch=cls.branch, phone_name="Desk", device_id="registered-test",
            secret_key="test-device-credential", is_registered=True,
        )

    @classmethod
    def make_branch(cls, name, code, **kwargs):
        return Branch.objects.create(
            spa_name=name, code=code, state="Gujarat", city="Ahmedabad", area="Navrangpura",
            postal_code=380009, address="Test address", **kwargs,
        )

    def setUp(self):
        self.android = self.client_for(self.manager, device=True)
        self.crm = self.client_for(self.admin)
        self.payload = {field: 0 for field in COUNT_FIELDS} | {"total_calls": 24, "remarks": "Initial"}

    def client_for(self, user, device=False):
        client = APIClient()
        headers = {"HTTP_AUTHORIZATION": f"Bearer {AccessToken.for_user(user)}"}
        if device:
            headers.update(HTTP_X_DEVICE_ID=self.device.device_id, HTTP_X_DEVICE_SECRET=self.device.secret_key)
        client.credentials(**headers)
        return client

    def submit(self):
        response = self.android.post(BASE + "android/", self.payload, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return DailyFeedback.objects.get(pk=response.data["id"])

    def test_requires_manager_and_matching_registered_active_device(self):
        self.assertEqual(APIClient().post(BASE + "android/", self.payload, format="json").status_code, 401)
        for client, expected in [
            (self.crm, 403),
            (self.client_for(self.manager), 401),
        ]:
            self.assertEqual(client.post(BASE + "android/", self.payload, format="json").status_code, expected)
        self.device.is_blocked = True
        self.device.save(update_fields=["is_blocked"])
        self.assertEqual(self.android.get(BASE + "android/").status_code, 401)
        self.device.is_blocked = False
        self.device.branch = self.other
        self.device.save(update_fields=["is_blocked", "branch"])
        self.assertEqual(self.android.get(BASE + "android/").status_code, 403)
        self.assertEqual(self.android.post(BASE + "android/", self.payload, format="json").status_code, 403)
        self.assertFalse(DailyFeedback.objects.exists())

    def test_all_counts_round_trip_across_ist_midnight(self):
        counts = {field: value for value, field in enumerate(COUNT_FIELDS, start=1)}
        before_midnight = datetime(2026, 6, 10, 18, 29, 59, tzinfo=utc.utc)
        midnight = before_midnight + timedelta(seconds=1)
        with timezone.override("Asia/Kolkata"), patch("django.utils.timezone.now", return_value=before_midnight):
            first = self.android.post(BASE + "android/", counts, format="json")
        self.assertEqual(first.status_code, 201, first.content)
        self.assertEqual(first.data["feedback_date"], "2026-06-10")
        self.assertEqual(parse_datetime(first.data["submitted_at"]), before_midnight)
        with timezone.override("Asia/Kolkata"), patch("django.utils.timezone.now", return_value=midnight):
            second = self.android.post(BASE + "android/", counts, format="json")
            duplicate = self.android.post(BASE + "android/", counts, format="json")
        self.assertEqual(second.status_code, 201, second.content)
        self.assertEqual(second.data["feedback_date"], "2026-06-11")
        self.assertEqual(parse_datetime(second.data["submitted_at"]), midnight)
        self.assertEqual(duplicate.status_code, 409)

        detail = self.crm.get(BASE + f"records/{second.data['id']}/")
        self.assertEqual(detail.data["source"], "android")
        self.assertEqual(detail.data["feedback_date"], "2026-06-11")
        self.assertEqual(parse_datetime(detail.data["submitted_at"]), midnight)
        self.assertEqual({field: second.data[field] for field in COUNT_FIELDS}, counts)
        self.assertEqual({field: detail.data[field] for field in COUNT_FIELDS}, counts)
        self.assertEqual(detail.data["appointments_calls"], 6)

        report = self.crm.get(BASE + "records/", {
            "start_date": "2026-06-10", "end_date": "2026-06-11", "branch": self.branch.pk,
        })
        self.assertEqual(report.data["count"], 2)
        self.assertEqual(report.data["totals"], {field: value * 2 for field, value in counts.items()})

    def test_identity_validation_and_duplicate_per_branch_day(self):
        for field, value in [
            ("branch", str(self.other.pk)), ("manager", str(self.peer.pk)), ("source", "crm"),
            ("feedback_date", "2026-01-01"), ("device", str(self.device.pk)),
            ("total_calls", -1), ("clients_visited", 1.5),
        ]:
            with self.subTest(field=field):
                response = self.android.post(BASE + "android/", self.payload | {field: value}, format="json")
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.data)

        missing = self.payload.copy()
        del missing["genuine_enquiries"]
        self.assertEqual(self.android.post(BASE + "android/", missing, format="json").status_code, 400)
        feedback = self.submit()
        self.assertEqual(feedback.feedback_date, timezone.localdate(feedback.submitted_at))
        self.assertEqual(feedback.source, "android")
        self.assertEqual((feedback.branch, feedback.manager, feedback.device), (self.branch, self.manager, self.device))
        peer = self.client_for(self.peer, device=True)
        self.assertEqual(peer.post(BASE + "android/", self.payload, format="json").status_code, 409)
        self.assertFalse(peer.get(BASE + "android/").data["can_submit_today"])
        self.assertEqual(peer.get(BASE + "android/").data["results"], [])
        with self.assertRaises(IntegrityError), transaction.atomic():
            DailyFeedback.objects.create(
                branch=self.branch, manager=self.peer, device=self.device,
                manager_name=self.peer.full_name, feedback_date=feedback.feedback_date, **self.payload,
            )
        self.assertEqual(DailyFeedback.objects.count(), 1)

    def test_local_date_and_fixed_edit_deadline_with_history(self):
        submitted = datetime(2026, 6, 10, 18, 40, tzinfo=utc.utc)
        with patch("django.utils.timezone.now", return_value=submitted):
            feedback = self.submit()
        self.assertEqual(str(feedback.feedback_date), "2026-06-11")
        self.assertEqual(feedback.submitted_at, submitted)
        self.assertEqual(feedback.updated_at, submitted)

        url = BASE + f"android/{feedback.pk}/"
        peer = self.client_for(self.peer, device=True)
        self.assertEqual(peer.patch(url, {"total_calls": 32}, format="json").status_code, 404)
        edited_at = submitted + timedelta(minutes=29, seconds=59)
        with patch("django.utils.timezone.now", return_value=edited_at):
            self.assertEqual(len(self.android.get(BASE + "android/").data["results"]), 1)
            self.assertEqual(self.android.patch(url, {"total_calls": 30}, format="json").status_code, 200)
            self.assertEqual(self.android.patch(url, {"total_calls": 30}, format="json").status_code, 200)
        feedback.refresh_from_db()
        self.assertEqual((feedback.submitted_at, feedback.updated_at), (submitted, edited_at))
        edit = FeedbackEdit.objects.get()
        self.assertEqual(edit.edited_at, edited_at)
        self.assertEqual(edit.editor, self.manager)
        self.assertEqual(edit.editor_name, self.manager.full_name)
        self.assertEqual(edit.changes, {"total_calls": {"before": 24, "after": 30}})

        with patch("django.utils.timezone.now", return_value=submitted + timedelta(minutes=30)):
            self.assertEqual(self.android.get(BASE + "android/").data["results"], [])
            self.assertEqual(self.android.patch(url, {"remarks": "Late"}, format="json").status_code, 403)
        with patch("django.utils.timezone.now", return_value=submitted + timedelta(minutes=30, seconds=1)):
            self.assertEqual(self.android.get(BASE + "android/").data["results"], [])
            self.assertEqual(self.android.patch(url, {"remarks": "Still late"}, format="json").status_code, 403)
        with patch("django.utils.timezone.now", return_value=submitted + timedelta(days=1)):
            self.assertTrue(self.android.get(BASE + "android/").data["can_submit_today"])
            response = self.android.post(
                BASE + "android/", {field: 0 for field in COUNT_FIELDS}, format="json"
            )
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.data["remarks"], "")
            self.assertEqual(response.data["feedback_date"], "2026-06-12")
        detail = self.crm.get(BASE + f"records/{feedback.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.data["edits"][0]["changes"], edit.changes)

    def test_crm_filters_reports_permissions_and_original_branch(self):
        feedback = self.submit()
        self.device.branch = self.other
        self.device.save(update_fields=["branch"])
        self.manager.branch = self.other
        self.manager.full_name = "Renamed Manager"
        self.manager.save(update_fields=["branch", "full_name"])

        self.assertEqual(self.android.get(BASE + "android/").data["results"], [])
        self.assertEqual(self.android.patch(BASE + f"android/{feedback.pk}/", self.payload, format="json").status_code, 404)
        self.assertEqual(self.client_for(self.area_manager).get(BASE + "records/").data["count"], 0)
        self.assertEqual(self.client_for(self.area_manager).get(BASE + f"records/{feedback.pk}/").status_code, 404)

        filters = {
            "country": "India", "state": self.area.city.state_id, "city": self.area.city_id, "area": self.area.pk,
            "branch": self.branch.pk, "manager": self.manager.pk,
            "start_date": feedback.feedback_date, "end_date": feedback.feedback_date,
        }
        records = self.crm.get(BASE + "records/", filters)
        self.assertEqual(records.status_code, 200, records.content)
        self.assertEqual(records.data["results"][0]["branch"], self.branch.pk)
        self.assertEqual(records.data["totals"]["total_calls"], 24)
        for key, value in [("country", "Canada"), ("branch", self.other.pk), ("manager", self.peer.pk)]:
            self.assertEqual(self.crm.get(BASE + "records/", filters | {key: value}).data["count"], 0)
        self.assertEqual(self.crm.get(BASE + "records/", {"branch": "invalid-uuid"}).status_code, 400)
        self.assertEqual(self.crm.get(BASE + "records/", {"end_date": "1900-01-01"}).data["count"], 0)
        detail = self.crm.get(BASE + f"records/{feedback.pk}/")
        self.assertEqual(detail.data["manager_name"], "Manager")
        self.assertEqual(detail.data["location"], {
            "country": "India", "state": "Gujarat", "city": "Ahmedabad", "area": "Navrangpura",
        })

        for status, branch, totals in [
            ("submitted", self.branch, {"submitted_days": 1, "pending_days": 0}),
            ("pending", self.other, {"submitted_days": 0, "pending_days": 1}),
        ]:
            report = self.crm.get(BASE + "branches/", {"status": status, "country": "India"})
            self.assertEqual(report.status_code, 200, report.content)
            self.assertEqual(report.data["results"][0]["id"], branch.pk)
            self.assertEqual(report.data["totals"], totals)
        report = self.crm.get(BASE + "branches/", {
            "start_date": feedback.feedback_date - timedelta(days=1),
            "end_date": feedback.feedback_date, "branch": self.branch.pk,
        })
        self.assertEqual(report.data["totals"], {"submitted_days": 1, "pending_days": 1})
        report = self.crm.get(BASE + "branches/", {"manager": self.manager.pk, "status": "pending"})
        self.assertEqual([row["id"] for row in report.data["results"]], [self.other.pk])

    def test_report_periods_use_ist_and_all_includes_history(self):
        first = datetime(2026, 6, 10, 18, 29, 59, tzinfo=utc.utc)
        midnight = first + timedelta(seconds=1)
        with patch("django.utils.timezone.now", return_value=first):
            self.submit()
        with patch("django.utils.timezone.now", return_value=midnight):
            self.submit()
            for period, start, end, count in [
                ("today", "2026-06-11", "2026-06-11", 1),
                ("yesterday", "2026-06-10", "2026-06-10", 1),
                ("all", "2026-06-10", "2026-06-11", 2),
                ("custom", "2026-06-10", "2026-06-11", 2),
            ]:
                params = {"period": period}
                if period == "custom":
                    params.update(start_date=start, end_date=end)
                response = self.crm.get(BASE + "records/", params)
                self.assertEqual(response.status_code, 200, response.content)
                self.assertEqual(str(response.data["start_date"]), start)
                self.assertEqual(str(response.data["end_date"]), end)
                self.assertEqual(response.data["count"], count)
            report = self.crm.get(BASE + "branches/", {"period": "all", "branch": self.other.pk})
            self.assertEqual(report.data["totals"], {"submitted_days": 0, "pending_days": 2})
            self.assertEqual(self.crm.get(BASE + "records/", {"period": "custom"}).status_code, 400)
            self.assertEqual(self.crm.get(BASE + "records/", {
                "period": "today", "start_date": "2026-06-10",
            }).status_code, 400)

    def test_four_submissions_cooldown_edit_and_midnight(self):
        start = datetime(2026, 6, 10, 3, 30, tzinfo=utc.utc)
        for index in range(4):
            at = start + timedelta(hours=4 * index)
            with patch("django.utils.timezone.now", return_value=at):
                row = self.submit()
                self.assertEqual(row.submission_sequence, index + 1)
                state = self.android.get(BASE + "android/").data
                self.assertEqual(state["submitted_count"], index + 1)
                self.assertTrue(state["daily_requirement_completed"])
                self.assertEqual(len(state["today_submissions"]), index + 1)
            if index < 3:
                with patch("django.utils.timezone.now", return_value=at + timedelta(hours=4, seconds=-1)):
                    blocked = self.android.post(BASE + "android/", self.payload, format="json")
                    self.assertEqual(blocked.data["code"], "cooldown")
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=12, minutes=29)):
            self.assertEqual(self.android.patch(BASE + f"android/{row.pk}/", {"total_calls": 31}, format="json").status_code, 200)
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=12, minutes=30)):
            self.assertEqual(self.android.patch(BASE + f"android/{row.pk}/", {"total_calls": 32}, format="json").status_code, 403)
            self.assertEqual(self.android.post(BASE + "android/", self.payload, format="json").data["code"], "daily_limit")
        row.refresh_from_db()
        self.assertEqual(row.submitted_at, start + timedelta(hours=12))
        with patch("django.utils.timezone.now", return_value=datetime(2026, 6, 10, 18, 30, tzinfo=utc.utc)):
            next_day = self.submit()
            self.assertEqual(next_day.submission_sequence, 1)
            self.assertEqual(str(next_day.feedback_date), "2026-06-11")

    def test_idempotent_replay_and_snapshot_reporting(self):
        key = str(uuid4())
        start = datetime(2026, 6, 10, 3, 30, tzinfo=utc.utc)
        with patch("django.utils.timezone.now", return_value=start):
            first = self.android.post(BASE + "android/", self.payload, format="json", HTTP_IDEMPOTENCY_KEY=key)
            replay = self.android.post(BASE + "android/", self.payload, format="json", HTTP_IDEMPOTENCY_KEY=key)
            self.assertEqual(first.data["id"], replay.data["id"])
            recovered = self.android.get(BASE + "android/", HTTP_IDEMPOTENCY_KEY=key)
            self.assertEqual(recovered.data["acknowledged_request_key"], key)
            peer = self.client_for(self.peer, device=True)
            self.assertIsNone(peer.get(BASE + "android/", HTTP_IDEMPOTENCY_KEY=key).data["acknowledged_request_key"])
            conflict = self.android.post(BASE + "android/", self.payload | {"total_calls": 25},
                                         format="json", HTTP_IDEMPOTENCY_KEY=key)
            self.assertEqual(conflict.data["code"], "request_key_conflict")
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=4)):
            self.payload["total_calls"] = 40
            self.submit()
            records = self.crm.get(BASE + "records/", {"period": "today"}).data
            self.assertEqual(records["count"], 2)
            self.assertEqual(records["totals"]["total_calls"], 40)
            report = self.crm.get(BASE + "branches/", {"period": "today"}).data
            self.assertEqual(report["submission_distribution"][2], 1)
            self.assertEqual(report["submission_distribution"][0], 1)
            self.assertEqual(report["totals"]["submitted_days"], 1)
            self.assertEqual(report["totals"]["pending_days"], 1)

    def test_branch_summary_does_not_allow_peer_edit(self):
        row = self.submit()
        peer = self.client_for(self.peer, device=True)
        state = peer.get(BASE + "android/").data
        self.assertEqual(state["submitted_count"], 1)
        self.assertFalse(state["today_submissions"][0]["can_edit"])
        self.assertNotIn("remarks", state["today_submissions"][0])
        self.assertEqual(state["results"], [])
        self.assertEqual(peer.patch(BASE + f"android/{row.pk}/", self.payload, format="json").status_code, 404)

    def test_reporting_uses_sequence_even_if_older_record_was_modified_later(self):
        start = datetime(2026, 6, 10, 3, 30, tzinfo=utc.utc)
        with patch("django.utils.timezone.now", return_value=start):
            first = self.submit()
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=4)):
            self.payload["total_calls"] = 40
            second = self.submit()
        # Simulate a historical correction with a later modification timestamp.
        DailyFeedback.objects.filter(pk=first.pk).update(total_calls=99, updated_at=start + timedelta(hours=5))
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=5)):
            report = self.crm.get(BASE + "records/", {"period": "today", "branch": self.branch.pk}).data
        self.assertEqual(report["count"], 2)
        self.assertEqual(report["totals"]["total_calls"], 40)
        self.assertEqual({str(row["id"]) for row in report["results"]}, {str(first.pk), str(second.pk)})


@skipUnless(connection.vendor == "postgresql", "Concurrent insert test requires PostgreSQL.")
class ConcurrentFeedbackTests(TransactionTestCase):
    def setUp(self):
        self.branch = CMFeedbackTests.make_branch("Concurrent", "CONCURRENT")
        self.devices = [
            Device.objects.create(branch=self.branch, device_id=f"race-device-{i}",
                secret_key=f"test-secret-{i}", is_registered=True)
            for i in range(2)
        ]
        self.tokens = [
            str(AccessToken.for_user(get_user_model().objects.create_user(
                email=f"race-{i}@example.com", full_name=f"Manager {i}",
                role="spa_manager", branch=self.branch,
            ))) for i in range(2)
        ]
        self.payload = {field: 0 for field in COUNT_FIELDS}

    def parallel(self, calls):
        barrier = Barrier(len(calls), timeout=15)

        def run(call):
            try:
                index, method, path, data, key = call
                headers = {"HTTP_AUTHORIZATION": f"Bearer {self.tokens[index]}",
                           "HTTP_X_DEVICE_ID": self.devices[index].device_id,
                           "HTTP_X_DEVICE_SECRET": self.devices[index].secret_key}
                if key:
                    headers["HTTP_IDEMPOTENCY_KEY"] = key
                client = APIClient()
                barrier.wait()
                response = getattr(client, method)(BASE + path, data, format="json", **headers)
                return response.status_code, response.data
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(calls)) as executor:
            return list(executor.map(run, calls))

    def test_multiple_managers_cooldown_and_four_slot_limit(self):
        start = datetime(2026, 6, 10, 3, 30, tzinfo=utc.utc)
        for sequence in range(1, 5):
            at = start + timedelta(hours=4 * (sequence - 1))
            with patch("django.utils.timezone.now", return_value=at):
                responses = self.parallel([
                    (i, "post", "android/", self.payload, str(uuid4())) for i in range(2)
                ])
            self.assertEqual(sorted(code for code, _ in responses), [201, 409])
            self.assertEqual(next(data["code"] for code, data in responses if code == 409),
                             "daily_limit" if sequence == 4 else "cooldown")
            self.assertEqual(DailyFeedback.objects.filter(branch=self.branch).count(), sequence)
        with patch("django.utils.timezone.now", return_value=start + timedelta(hours=12, minutes=1)):
            responses = self.parallel([(i, "post", "android/", self.payload, str(uuid4())) for i in range(2)])
        self.assertEqual([code for code, _ in responses], [409, 409])
        self.assertTrue(all(data["code"] == "daily_limit" for _, data in responses))
        self.assertEqual(list(DailyFeedback.objects.filter(branch=self.branch).order_by("submission_sequence")
                              .values_list("submission_sequence", flat=True)), [1, 2, 3, 4])

    def test_simultaneous_idempotent_replay(self):
        key = str(uuid4())
        responses = self.parallel([(0, "post", "android/", self.payload, key) for _ in range(2)])
        self.assertEqual(sorted(code for code, _ in responses), [200, 201])
        self.assertEqual(responses[0][1]["id"], responses[1][1]["id"])
        self.assertEqual(DailyFeedback.objects.filter(branch=self.branch).count(), 1)

    def test_edit_and_submission_are_serialized_without_resetting_cooldown(self):
        start = datetime(2026, 6, 10, 3, 30, tzinfo=utc.utc)
        with patch("django.utils.timezone.now", return_value=start):
            code, data = self.parallel([(0, "post", "android/", self.payload, str(uuid4()))])[0]
        self.assertEqual(code, 201)
        path = f"android/{data['id']}/"
        with patch("django.utils.timezone.now", return_value=start + timedelta(minutes=5)):
            responses = self.parallel([
                (0, "patch", path, {"total_calls": 12}, None),
                (0, "patch", path, {"remarks": "Corrected"}, None),
                (1, "post", "android/", self.payload, str(uuid4())),
            ])
        self.assertEqual([code for code, _ in responses], [200, 200, 409])
        row = DailyFeedback.objects.get(pk=data["id"])
        self.assertEqual((row.total_calls, row.remarks, row.submitted_at), (12, "Corrected", start))
        self.assertEqual(row.edits.count(), 2)
        self.assertEqual(DailyFeedback.objects.filter(branch=self.branch).count(), 1)

    def test_midnight_ist_resets_allowance_under_contention(self):
        before = datetime(2026, 6, 10, 18, 29, 59, tzinfo=utc.utc)
        with patch("django.utils.timezone.now", return_value=before):
            code, _ = self.parallel([(0, "post", "android/", self.payload, str(uuid4()))])[0]
        self.assertEqual(code, 201)
        with patch("django.utils.timezone.now", return_value=before + timedelta(seconds=1)):
            responses = self.parallel([(i, "post", "android/", self.payload, str(uuid4())) for i in range(2)])
        self.assertEqual(sorted(code for code, _ in responses), [201, 409])
        self.assertEqual(list(DailyFeedback.objects.filter(branch=self.branch).order_by("feedback_date")
                              .values_list("feedback_date", "submission_sequence")),
                         [(before.astimezone(ZoneInfo("Asia/Kolkata")).date(), 1),
                          ((before + timedelta(seconds=1)).astimezone(ZoneInfo("Asia/Kolkata")).date(), 1)])

    def test_simultaneous_managers_can_create_only_one_record_for_the_branch(self):
        responses = self.parallel([(i, "post", "android/", self.payload, str(uuid4())) for i in range(2)])
        self.assertEqual(sorted(code for code, _ in responses), [201, 409])
        self.assertEqual(DailyFeedback.objects.filter(branch=self.branch).count(), 1)


class FeedbackMigrationTests(TransactionTestCase):
    def test_existing_feedback_and_edits_survive_upgrade(self):
        branch = CMFeedbackTests.make_branch("Migration", "MIGRATION")
        manager = get_user_model().objects.create_user(
            email="migration@example.com", full_name="Original", role="spa_manager", branch=branch)
        device = Device.objects.create(branch=branch, device_id="migration-test",
            secret_key="test-device-credential", is_registered=True)
        executor = MigrationExecutor(connection)
        old = [("cmfeedback", "0001_initial")]
        latest = [("cmfeedback", "0002_daily_submissions")]
        try:
            executor.migrate(old)
            historical = executor.loader.project_state(old).apps
            Feedback = historical.get_model("cmfeedback", "DailyFeedback")
            Edit = historical.get_model("cmfeedback", "FeedbackEdit")
            row = Feedback.objects.create(branch_id=branch.pk, manager_id=manager.pk, device_id=device.pk,
                manager_name="Original", feedback_date="2026-06-10", **{field: 7 for field in COUNT_FIELDS})
            edit = Edit.objects.create(feedback_id=row.pk, editor_id=manager.pk, editor_name="Original",
                changes={"total_calls": {"before": 6, "after": 7}})
            MigrationExecutor(connection).migrate(latest)
            upgraded = DailyFeedback.objects.get(pk=row.pk)
            self.assertEqual((upgraded.branch_id, upgraded.manager_id, upgraded.device_id, upgraded.submission_sequence),
                             (branch.pk, manager.pk, device.pk, 1))
            self.assertEqual(upgraded.total_calls, 7)
            self.assertEqual(FeedbackEdit.objects.get(pk=edit.pk).feedback_id, row.pk)
        finally:
            MigrationExecutor(connection).migrate(latest)
