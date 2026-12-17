export const SITE_TITLE = 'Morphe Builds';

export const TABS = [
  { id: 'store', label: 'Store', mobileLabel: 'Store', pageTitle: 'Store' },
  { id: 'request', label: 'Request build', mobileLabel: 'Request', pageTitle: 'Request build' },
  { id: 'logs', label: 'Build Logs', mobileLabel: 'Logs', pageTitle: 'Build Logs' },
  { id: 'info', label: 'Info', mobileLabel: 'Info', pageTitle: 'Info' },
];

export function getPageTitle(tabId) {
  const tab = TABS.find((t) => t.id === tabId);
  return tab ? `${tab.pageTitle} - ${SITE_TITLE}` : SITE_TITLE;
}
