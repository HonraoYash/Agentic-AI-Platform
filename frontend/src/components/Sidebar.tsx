import { MessageSquare, Bot, Wrench, Network, Shield, LogOut, ChevronDown } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';
import { useState } from 'react';
import clsx from 'clsx';
import type { TabId } from '../types';

interface SidebarProps {
  activeTab: TabId;
  onTabChange: (tab: TabId) => void;
  onSignOut: () => void;
  userEmail: string;
  userDisplayName: string | null;
  isPlatformAdmin: boolean;
}

const Sidebar: React.FC<SidebarProps> = ({
  activeTab,
  onTabChange,
  onSignOut,
  userEmail,
  userDisplayName,
  isPlatformAdmin,
}) => {
  const [userMenuOpen, setUserMenuOpen] = useState(false);

  const mainTabs: { id: TabId; label: string; icon: LucideIcon }[] = [
    { id: 'chat',   label: 'Chat',         icon: MessageSquare },
    { id: 'agent',  label: 'Create Agent', icon: Bot },
    { id: 'tool',   label: 'Create Tool',  icon: Wrench },
    { id: 'recipe', label: 'Recipe',       icon: Network },
  ];

  const initials = (userDisplayName ?? userEmail)
    .split(' ')
    .map((p) => p[0])
    .slice(0, 2)
    .join('')
    .toUpperCase();

  return (
    <div className="w-60 h-screen bg-platform-sidebar border-r border-platform-border flex flex-col shrink-0">

      {/* Logo / Brand */}
      <div className="flex items-center gap-2.5 px-4 py-5 border-b border-platform-border">
        <div
          className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
          style={{
            backgroundColor: 'color-mix(in srgb, var(--text-highlight) 16%, transparent)',
          }}
        >
          <Bot size={16} className="text-platform-highlight" />
        </div>
        <div className="min-w-0">
          <p className="text-platform-highlight font-semibold text-sm leading-none truncate">FlowRAG</p>
          <p
            className="text-xs mt-0.5 font-medium truncate"
            style={{ color: 'color-mix(in srgb, var(--text-highlight) 72%, var(--text-muted))' }}
          >
            Agentic AI Platform
          </p>
        </div>
      </div>

      {/* Main navigation */}
      <nav className="flex-1 p-2 space-y-0.5 overflow-y-auto">
        <p className="px-3 pt-3 pb-1.5 text-[10px] font-semibold text-platform-muted uppercase tracking-widest">
          Workspace
        </p>
        {mainTabs.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onTabChange(tab.id)}
              className={clsx(
                'w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-all duration-150 text-sm font-medium',
                active
                  ? 'bg-platform-accent text-platform-accent-text shadow-sm'
                  : 'text-platform-muted hover:bg-platform-hover hover:text-platform-ink'
              )}
            >
              <Icon size={16} className={active ? 'text-platform-accent-text' : 'text-platform-muted'} />
              {tab.label}
            </button>
          );
        })}

        {/* Platform Admin tab — only visible to platform admins */}
        {isPlatformAdmin && (
          <>
            <p className="px-3 pt-5 pb-1.5 text-[10px] font-semibold text-platform-muted uppercase tracking-widest">
              Platform
            </p>
            <button
              type="button"
              onClick={() => onTabChange('admin')}
              className={clsx(
                'w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-all duration-150 text-sm font-medium',
                activeTab === 'admin'
                  ? 'bg-platform-accent text-platform-accent-text shadow-sm'
                  : 'text-platform-muted hover:bg-platform-hover hover:text-platform-ink'
              )}
            >
              <Shield size={16} className={activeTab === 'admin' ? 'text-platform-accent-text' : 'text-platform-muted'} />
              Admin Panel
            </button>
          </>
        )}
      </nav>

      {/* User footer */}
      <div className="p-2 border-t border-platform-border">
        <div className="relative">
          <button
            type="button"
            onClick={() => setUserMenuOpen((o) => !o)}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-platform-hover transition-all duration-150 group"
          >
            {/* Avatar */}
            <div className="w-7 h-7 rounded-full bg-platform-accent/15 flex items-center justify-center shrink-0 text-xs font-semibold text-platform-accent">
              {initials || '?'}
            </div>
            <div className="flex-1 min-w-0 text-left">
              <p className="text-platform-ink text-xs font-medium truncate leading-none">
                {userDisplayName ?? 'You'}
              </p>
              <p className="text-platform-muted text-[10px] truncate mt-0.5">{userEmail}</p>
            </div>
            <ChevronDown
              size={14}
              className={clsx(
                'text-platform-muted transition-transform duration-200',
                userMenuOpen && 'rotate-180'
              )}
            />
          </button>

          {/* Dropdown */}
          {userMenuOpen && (
            <div className="absolute bottom-full left-0 right-0 mb-1 bg-platform-canvas border border-platform-border rounded-xl overflow-hidden shadow-lg">
              {isPlatformAdmin && (
                <div className="px-3 py-2 border-b border-platform-border">
                  <span className="flex items-center gap-1.5 text-xs text-platform-accent">
                    <Shield size={11} /> Platform Admin
                  </span>
                </div>
              )}
              <button
                type="button"
                onClick={() => { setUserMenuOpen(false); onSignOut(); }}
                className="w-full flex items-center gap-2.5 px-3 py-2.5 text-sm text-platform-muted hover:text-platform-ink hover:bg-platform-hover transition-colors"
              >
                <LogOut size={14} />
                Sign out
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

// Need React import for JSX
import React from 'react';
export default Sidebar;
