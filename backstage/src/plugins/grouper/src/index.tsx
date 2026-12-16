import { PageBlueprint, createFrontendPlugin, createRouteRef } from '@backstage/frontend-plugin-api';
import { Icon } from '@blueprintjs/core';

const root = createRouteRef();
const page = PageBlueprint.make({
  params: {
    path: '/grouper', title: 'Grouper', icon: <Icon icon="people" size={24} />, routeRef: root,
    loader: () => import('./groups').then(module => <module.Groups />),
  },
});
export default createFrontendPlugin({
  pluginId: 'grouper', routes: { root }, extensions: [page],
});
