// Clicking the toolbar icon (or its shortcut) is what grants activeTab, so the
// click itself is the scan request. The panel picks it up from storage.
chrome.action.onClicked.addListener(async (tab) => {
  if (tab.id === undefined) return;
  // open() must run before any await, while the click still counts.
  const opened = chrome.sidePanel.open({ windowId: tab.windowId });
  const request = { id: crypto.randomUUID(), tabId: tab.id, windowId: tab.windowId };
  try {
    await Promise.all([opened, chrome.storage.session.set({ scanRequest: request })]);
  } catch (e) {
    console.error("Could not open the side panel", e);
  }
});

chrome.runtime.onInstalled.addListener(async () => {
  // Keep stored data away from anything running inside web pages.
  await chrome.storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" });
});
