import React, { Suspense, lazy } from 'react';
import { Routes, Route, Navigate } from 'react-router-dom';
import PrivateRoute from './PrivateRoute';
import RoleRoute from './RoleRoute';
import { ROUTES } from './routeConfig';
import DashboardLayout from '../layouts/DashboardLayout';
import AuthLayout from '../layouts/AuthLayout';

// Lazy load pages
const Login = lazy(() => import('../modules/auth/pages/Login'));
const DashboardHome = lazy(() => import('../modules/dashboard/pages/DashboardHome'));
const UserList = lazy(() => import('../modules/users/pages/UserList'));
const LoginRecords = lazy(() => import('../modules/users/pages/LoginRecords'));
const InternalAPI = lazy(() => import('../modules/internal-api/InternalAPI'));
const BranchList = lazy(() => import('../modules/branches/pages/BranchList'));
const GroupList = lazy(() => import('../modules/branches/pages/GroupList'));
const Branch = lazy(() => import('../modules/branches/pages/Branch'));
const BranchView = lazy(() => import('../modules/branches/pages/BranchView'));
const DeviceList = lazy(() => import('../modules/devices/pages/DeviceList'));
const CallLogSummary = lazy(() => import('../modules/calllogs/pages/CallLogSummary'));
const CallLogList = lazy(() => import('../modules/calllogs/pages/CallLogList'));
const AnalyticsDashboard = lazy(() => import('../modules/analytics/pages/AnalyticsDashboard'));
const ExportHistory = lazy(() => import('../modules/exports/pages/ExportHistory'));
const DeviceHealth = lazy(() => import('../modules/monitoring/pages/DeviceHealth'));
const ContactList = lazy(() => import('../modules/contacts/pages/ContactList'));
const Locations = lazy(() => import('../modules/locations/locations'));
const NotificationList = lazy(() => import('../modules/notifications/pages/NotificationList'));
const WebLeadsDashboard = lazy(() => import('../modules/webleads/pages/WebLeadsDashboard'));
const WebsiteFormsPage = lazy(() => import('../modules/webleads/pages/WebsiteFormsPage'));
const WebsiteServicesPage = lazy(() => import('../modules/webleads/pages/WebsiteServicesPage'));
const WebsiteFormCreatePage = lazy(() => import('../modules/webleads/pages/WebsiteFormCreatePage'));
const WebsiteFormDetailPage = lazy(() => import('../modules/webleads/pages/WebsiteFormDetailPage'));
const WebsiteFormEditPage = lazy(() => import('../modules/webleads/pages/WebsiteFormEditPage'));
const WebsiteLeadsPage = lazy(() => import('../modules/webleads/pages/WebsiteLeadsPage'));
const WebsiteLeadDetailPage = lazy(() => import('../modules/webleads/pages/WebsiteLeadDetailPage'));
const PendingWebsiteLeadsPage = lazy(() => import('../modules/webleads/pages/PendingWebsiteLeadsPage'));
const WebLeadAnalyticsPage = lazy(() => import('../modules/webleads/pages/WebLeadAnalyticsPage'));
const BranchWebsitePerformancePage = lazy(() => import('../modules/webleads/pages/BranchWebsitePerformancePage'));
const IntegrationHelpPage = lazy(() => import('../modules/webleads/pages/IntegrationHelpPage'));
const CMFeedbackPage = lazy(() => import('../modules/cmfeedback/CMFeedbackPage'));




const Loading = () => <div>Loading...</div>;

export const AppRoutes = () => {
    return (
        <Suspense fallback={<Loading />}>
            <Routes>
                {/* Public Routes */}
                <Route element={<AuthLayout />}>
                    <Route path={ROUTES.LOGIN} element={<Login />} />
                </Route>

                {/* Private Routes */}
                <Route element={<PrivateRoute />}>
                    <Route element={<DashboardLayout />}>
                        <Route path={ROUTES.DASHBOARD} element={<DashboardHome />} />
                        {/* BRANCH SUB-MODULE WITH NESTED TABS */}
                        <Route path={ROUTES.BRANCHES} element={<Branch />}>
                            <Route index element={<BranchList />} />
                            <Route path="groups" element={<GroupList />} />
                            <Route path=":id" element={<BranchView />} />
                        </Route>

                        <Route path={ROUTES.DEVICES} element={<DeviceList />} />
                        <Route path={ROUTES.CALLLOGS} element={<CallLogSummary />} />
                        <Route path={ROUTES.CALLLOG_DETAILS} element={<CallLogList />} />
                        <Route path={ROUTES.ANALYTICS} element={<AnalyticsDashboard />} />
                        <Route path={ROUTES.EXPORTS} element={<ExportHistory />} />
                        <Route path={ROUTES.MONITORING} element={<DeviceHealth />} />
                        <Route path={ROUTES.CONTACTS} element={<ContactList />} />
                        <Route path={ROUTES.LOCATIONS} element={<Locations />} />
                        <Route path={ROUTES.NOTIFICATIONS} element={<NotificationList />} />
                        <Route path="/web-leads" element={<Navigate to={ROUTES.WEB_LEADS_DASHBOARD} replace />} />
                        <Route path={ROUTES.WEB_LEADS_DASHBOARD} element={<WebLeadsDashboard />} />
                        <Route path={ROUTES.WEB_LEADS_FORMS} element={<WebsiteFormsPage />} />
                        <Route element={<RoleRoute allowedRoles={['admin', 'super_admin']} />}>
                            <Route path={ROUTES.WEB_LEADS_SERVICES} element={<WebsiteServicesPage />} />
                        </Route>
                        <Route path={ROUTES.WEB_LEADS_FORM_CREATE} element={<WebsiteFormCreatePage />} />
                        <Route path={ROUTES.WEB_LEADS_FORM_DETAIL} element={<WebsiteFormDetailPage />} />
                        <Route path={ROUTES.WEB_LEADS_FORM_EDIT} element={<WebsiteFormEditPage />} />
                        <Route path={ROUTES.WEB_LEADS_LEADS} element={<WebsiteLeadsPage />} />
                        <Route path={ROUTES.WEB_LEADS_LEAD_DETAIL} element={<WebsiteLeadDetailPage />} />
                        <Route path={ROUTES.WEB_LEADS_PENDING} element={<PendingWebsiteLeadsPage />} />
                        <Route path={ROUTES.WEB_LEADS_ANALYTICS} element={<WebLeadAnalyticsPage />} />
                        <Route path={ROUTES.WEB_LEADS_BRANCH_PERFORMANCE} element={<BranchWebsitePerformancePage />} />
                        <Route path={ROUTES.WEB_LEADS_INTEGRATION_HELP} element={<IntegrationHelpPage />} />
                        <Route path={ROUTES.CM_FEEDBACK} element={<CMFeedbackPage />} />

                        {/* Super Admin Only Routes */}
                        <Route element={<RoleRoute allowedRoles={['super_admin']} />}>
                            <Route path={ROUTES.USERS} element={<UserList />} />
                            <Route path={ROUTES.USERS_LOGIN_HISTORY} element={<LoginRecords />} />
                            <Route path={ROUTES.INTERNAL_API} element={<InternalAPI />} />
                        </Route>
                    </Route>

                </Route>

                {/* Catch all */}
                <Route path="*" element={<Navigate to={ROUTES.DASHBOARD} replace />} />
            </Routes>
        </Suspense>
    );
};
