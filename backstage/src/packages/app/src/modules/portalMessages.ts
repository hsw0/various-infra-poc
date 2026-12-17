import { coreComponentsTranslationRef } from '@backstage/core-components';
import { createFrontendModule, createTranslationMessages } from '@backstage/frontend-plugin-api';
import { TranslationBlueprint } from '@backstage/plugin-app-react';
import { notificationsTranslationRef } from '@backstage/plugin-notifications';
import { searchTranslationRef } from '@backstage/plugin-search';
import { userSettingsTranslationRef } from '@backstage/plugin-user-settings';

const search = createTranslationMessages({
  ref: searchTranslationRef,
  messages: {
    'sidebarSearchModal.title': '검색',
    'searchModal.viewFullResults': '전체 검색 결과 보기',
    'searchType.allResults': '전체 결과',
    'searchType.tabs.allTitle': '전체',
    'searchType.accordion.allTitle': '전체',
    'searchType.accordion.collapse': '접기',
    'searchType.accordion.numberOfResults': '검색 결과 {{number}}건',
  },
});

// The shared table and the notifications table use the same pagination tokens.
const pagination = {
  'table.pagination.firstTooltip': '첫 페이지',
  'table.pagination.previousTooltip': '이전 페이지',
  'table.pagination.nextTooltip': '다음 페이지',
  'table.pagination.lastTooltip': '마지막 페이지',
  'table.pagination.labelDisplayedRows': '전체 {count}건 중 {from}~{to}건',
  'table.pagination.labelRowsSelect': '건씩 보기',
};

const common = createTranslationMessages({
  ref: coreComponentsTranslationRef,
  messages: {
    ...pagination,
    'table.toolbar.search': '검색',
    'table.header.actions': '작업',
    'table.filter.title': '필터',
    'table.filter.clearAll': '필터 초기화',
    'table.filter.placeholder': '전체 결과',
    'table.body.emptyDataSourceMessage': '표시할 항목이 없습니다.',
    skipToContent: '본문 바로 가기',
    'copyTextButton.tooltipText': '클립보드에 복사했습니다.',
    'supportButton.title': '도움말',
    'supportButton.close': '닫기',
    'errorPage.title': '페이지를 열 수 없습니다.',
    'errorPage.subtitle': '오류 {{status}} · {{statusMessage}}',
    'errorPage.goBack': '이전 화면으로',
    'errorPage.showMoreDetails': '자세히 보기',
    'errorPage.showLessDetails': '접기',
  },
});

const notifications = createTranslationMessages({
  ref: notificationsTranslationRef,
  messages: {
    ...pagination,
    'notificationsPage.title': '알림',
    // Both forms are used by the default language's plural rules.
    'notificationsPage.tableTitle.all_one': '전체 알림 {{count}}건',
    'notificationsPage.tableTitle.all_other': '전체 알림 {{count}}건',
    'notificationsPage.tableTitle.saved_one': '저장한 알림 {{count}}건',
    'notificationsPage.tableTitle.saved_other': '저장한 알림 {{count}}건',
    'notificationsPage.tableTitle.unread_one': '읽지 않은 알림 {{count}}건',
    'notificationsPage.tableTitle.unread_other': '읽지 않은 알림 {{count}}건',
    'notificationsPage.tableTitle.read_one': '읽은 알림 {{count}}건',
    'notificationsPage.tableTitle.read_other': '읽은 알림 {{count}}건',
    'filters.title': '알림 필터',
    'filters.view.label': '보기',
    'filters.view.unread': '읽지 않은 알림',
    'filters.view.read': '읽은 알림',
    'filters.view.saved': '저장한 알림',
    'filters.view.all': '전체',
    'filters.createdAfter.label': '받은 기간',
    'filters.createdAfter.placeholder': '기간 선택',
    'filters.createdAfter.last24h': '최근 24시간',
    'filters.createdAfter.lastWeek': '최근 7일',
    'filters.createdAfter.anyTime': '전체 기간',
    'filters.sortBy.label': '정렬',
    'filters.sortBy.placeholder': '정렬 기준 선택',
    'filters.sortBy.newest': '최신순',
    'filters.sortBy.oldest': '오래된 순',
    'filters.sortBy.topic': '주제순',
    'filters.sortBy.origin': '보낸 서비스순',
    'filters.severity.label': '최소 중요도',
    'filters.severity.critical': '긴급',
    'filters.severity.high': '높음',
    'filters.severity.normal': '보통',
    'filters.severity.low': '낮음',
    'filters.topic.label': '주제',
    'filters.topic.anyTopic': '모든 주제',
    'table.emptyMessage': '표시할 알림이 없습니다.',
    'table.bulkActions.markAllRead': '모두 읽음으로 표시',
    'table.bulkActions.markSelectedAsRead': '선택한 알림 읽음으로 표시',
    'table.bulkActions.returnSelectedAmongUnread': '선택한 알림 안 읽음으로 표시',
    'table.bulkActions.saveSelectedForLater': '선택한 알림 저장',
    'table.bulkActions.undoSaveForSelected': '선택한 알림 저장 취소',
    'table.confirmDialog.title': '모두 읽음으로 표시할까요?',
    'table.confirmDialog.markAllReadDescription': '모든 알림을 읽음으로 표시합니다.',
    'table.confirmDialog.markAllReadConfirmation': '모두 읽음으로 표시',
    'table.confirmDialog.cancel': '취소',
    'table.errors.markAllReadFailed': '모든 알림을 읽음으로 표시하지 못했습니다.',
    'settings.title': '알림 설정',
    'settings.errorTitle': '알림 설정을 불러오지 못했습니다.',
    'settings.noSettingsAvailable': '지금은 변경할 수 있는 알림 설정이 없습니다.',
    'settings.table.origin': '보낸 서비스',
    'settings.table.topic': '주제',
  },
});

const settings = createTranslationMessages({
  ref: userSettingsTranslationRef,
  messages: {
    'profileCard.title': '내 프로필',
    'identityCard.title': '포털 계정',
    'identityCard.noIdentityTitle': '포털 계정 정보가 없습니다.',
    'identityCard.userEntity': '사용자',
    'identityCard.ownershipEntities': '사용자와 소속 그룹',
    'appearanceCard.title': '화면 설정',
    'themeToggle.title': '화면 모드',
    'themeToggle.description': '밝은 화면과 어두운 화면 중에서 선택합니다.',
    'themeToggle.select': '{{theme}} 선택',
    'themeToggle.selectAuto': '기기 설정에 맞추기',
    'themeToggle.names.light': '라이트 모드',
    'themeToggle.names.dark': '다크 모드',
    'themeToggle.names.auto': '자동',
    'pinToggle.title': '사이드바 고정',
    'pinToggle.description': '왼쪽 메뉴를 항상 펼쳐 둡니다.',
    'pinToggle.switchTitles.pin': '사이드바 고정',
    'pinToggle.switchTitles.unpin': '사이드바 고정 해제',
    'pinToggle.ariaLabelTitle': '사이드바 고정 여부',
    'signOutMenu.title': '로그아웃',
    'signOutMenu.moreIconTitle': '더 보기',
    'authProviders.title': '로그인 연동',
    'providerSettingsItem.title.signIn': '{{title}} 로그인',
    'providerSettingsItem.title.signOut': '{{title}} 로그아웃',
    'providerSettingsItem.buttonTitle.signIn': '로그인',
    'providerSettingsItem.buttonTitle.signOut': '로그아웃',
    'featureFlags.title': '실험 기능',
    'featureFlags.description': '설정을 바꾼 뒤 페이지를 새로 고쳐 주세요.',
    'featureFlags.emptyFlags.title': '사용할 수 있는 실험 기능이 없습니다.',
    'featureFlags.filterTitle': '검색',
    'featureFlags.clearFilter': '검색 초기화',
  },
});

export const portalMessages = createFrontendModule({
  pluginId: 'app',
  extensions: [search, common, notifications, settings].map(resource =>
    TranslationBlueprint.make({ name: resource.id, params: { resource } }),
  ),
});
