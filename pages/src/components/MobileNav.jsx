import React from 'react';
import { LayoutGrid, ScrollText, Info, PackagePlus } from 'lucide-react';
import { TABS } from '../utils/tabs';

const TAB_ICONS = {
  store: LayoutGrid,
  request: PackagePlus,
  logs: ScrollText,
  info: Info,
};

export function MobileNav({ activeTab, setActiveTab }) {
  return (
    <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-background border-t border-border z-50">
      <div className="grid grid-cols-4 px-2 pb-[env(safe-area-inset-bottom)]">
        {TABS.map((tab) => {
          const Icon = TAB_ICONS[tab.id];
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              aria-current={isActive ? 'page' : undefined}
              className="relative flex flex-col items-center gap-1 py-2.5 text-muted-foreground transition-colors"
            >
              <span
                className={`absolute top-0 h-0.5 w-12 rounded-full transition-colors ${
                  isActive ? 'bg-foreground' : 'bg-transparent'
                }`}
              />
              <Icon
                size={20}
                className={isActive ? 'text-foreground' : 'text-muted-foreground'}
              />
              <span
                className={`text-[11px] ${
                  isActive ? 'text-foreground font-semibold' : 'font-medium'
                }`}
              >
                {tab.mobileLabel}
              </span>
            </button>
          );
        })}
      </div>
    </nav>
  );
}
