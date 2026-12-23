import { PageBlueprint, createFrontendPlugin, createRouteRef } from '@backstage/frontend-plugin-api';
import { Icon, type IconName } from '@blueprintjs/core';

export { useToolAccess } from './client';
export const loadProfiles = () => import('./profile');

const root = createRouteRef();
function page(path: string, title: string, icon: IconName, name?: string) {
  return PageBlueprint.make({
    name,
    params: {
      path, title, icon: <Icon icon={icon} size={22} />, routeRef: name ? createRouteRef() : root,
      noHeader: true,
      loader: () => import('./groups').then(module => <module.Groups page={name || 'tools'} />),
    },
  });
}

export default createFrontendPlugin({
  pluginId: 'grouper',
  routes: { root },
  extensions: [
    page('/grouper', '업무 도구', 'applications'),
    page('/my-services', '내 서비스', 'application', 'services'),
    page('/my-requests', '내 신청', 'history', 'requests'),
    page('/approvals', '승인함', 'inbox', 'approvals'),
    page('/seat-assignments', '좌석 배정', 'id-number', 'assignments'),
  ],
});
