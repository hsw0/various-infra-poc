import {
  Sidebar,
  SidebarDivider,
  SidebarGroup,
  SidebarItem,
  SidebarScrollWrapper,
  SidebarSpace,
} from '@backstage/core-components';
import { NavContentBlueprint } from '@backstage/plugin-app-react';
import { Icon, type IconName } from '@blueprintjs/core';
import { AccountMenu } from '../../AccountMenu';
import { SidebarLogo } from './SidebarLogo';
import { SidebarSearchModal } from '@backstage/plugin-search';
import { UserSettingsSignInAvatar } from '@backstage/plugin-user-settings';
import { NotificationsSidebarItem } from '@backstage/plugin-notifications';
import { useToolAccess } from '@portal/plugin-grouper';

const icons: Record<string, IconName> = {
  'page:catalog': 'box',
  'page:api-docs': 'code',
  'page:catalog-graph': 'graph',
  'page:home': 'bookmark',
  'page:app-visualizer': 'diagram-tree',
  'page:user-settings': 'cog',
};
const SearchIcon = () => <Icon icon="search" size={20} />;
const BellIcon = () => <Icon icon="notifications" size={20} />;

export const SidebarContent = NavContentBlueprint.make({
  params: {
    component: ({ navItems }) => {
      const { reviewer, operator } = useToolAccess();
      const nav = navItems.withComponent(item => {
        const icon = icons[item.node.spec.id];
        return <SidebarItem icon={() => icon ? <Icon icon={icon} size={20} /> : item.icon}
          to={item.href} text={item.title} />;
      });

      // Keep the standard search modal and the unread notification count.
      nav.take('page:search');
      nav.take('page:notifications');
      const approvals = nav.take('page:grouper/approvals');
      const assignments = nav.take('page:grouper/assignments');

      return (
        <Sidebar>
          <SidebarLogo />
          <SidebarGroup label="검색" icon={<Icon icon="search" size={24} />} to="/search">
            <SidebarSearchModal icon={SearchIcon} />
          </SidebarGroup>
          <SidebarDivider />
          <SidebarGroup label="메뉴" icon={<Icon icon="menu" size={24} />}>
            {nav.take('page:grouper')}
            {nav.take('page:grouper/services')}
            {nav.take('page:grouper/requests')}
            {reviewer && approvals}
            {operator && assignments}
            <SidebarDivider />
            <SidebarScrollWrapper>
              {nav.take('page:catalog')}
              {nav.take('page:api-docs')}
              {nav.take('page:catalog-graph')}
              {nav.rest({ sortBy: 'title' })}
            </SidebarScrollWrapper>
          </SidebarGroup>
          <SidebarSpace />
          <SidebarDivider />
          <NotificationsSidebarItem text="알림" icon={BellIcon} />
          <SidebarDivider />
          <SidebarGroup
            label="설정"
            icon={<UserSettingsSignInAvatar />}
          >
            {nav.take('page:app-visualizer')}
            {nav.take('page:user-settings')}
            <AccountMenu />
          </SidebarGroup>
        </Sidebar>
      );
    },
  },
});
