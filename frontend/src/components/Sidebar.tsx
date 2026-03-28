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
    <div className="w-60 h-screen bg-[#0d0d14] border-r border-white/5 flex flex-col shrink-0">

      {/* Logo / Brand */}
      <div className="flex items-center gap-2.5 px-4 py-5 border-b border-white/5">
        <div className="w-8 h-8 rounded-lg bg-indigo-600 flex items-center justify-center shrink-0 shadow-lg shadow-indigo-900/50">
          <Bot size={16} className="text-white" />
        </div>
        <div className="min-w-0">
          <p className="text-white font-semibold text-sm leading-none truncate">Agentic AI</p>
          <p className="text-white/30 text-xs mt-0.5">Platform</p>
        </div>
      </div>

      {/* Main navigation */}
      <nav className="flex-1 p-2 space-y-0.5 overflow-y-auto">
        <p className="px-3 pt-3 pb-1.5 text-[10px] font-semibold text-white/25 uppercase tracking-widest">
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
                  ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-900/30'
                  : 'text-white/50 hover:bg-white/5 hover:text-white/80'
              )}
            >
              <Icon size={16} className={active ? 'text-white' : 'text-white/40'} />
              {tab.label}
            </button>
          );
        })}

        {/* Platform Admin tab — only visible to platform admins */}
        {isPlatformAdmin && (
          <>
            <p className="px-3 pt-5 pb-1.5 text-[10px] font-semibold text-white/25 uppercase tracking-widest">
              Platform
            </p>
            <button
              type="button"
              onClick={() => onTabChange('admin')}
              className={clsx(
                'w-full flex items-center gap-3 px-3 py-2.5 rounded-xl transition-all duration-150 text-sm font-medium',
                activeTab === 'admin'
                  ? 'bg-violet-600 text-white shadow-lg shadow-violet-900/30'
                  : 'text-white/50 hover:bg-white/5 hover:text-white/80'
              )}
            >
              <Shield size={16} className={activeTab === 'admin' ? 'text-white' : 'text-white/40'} />
              Admin Panel
            </button>
          </>
        )}
      </nav>

      {/* User footer */}
      <div className="p-2 border-t border-white/5">
        <div className="relative">
          <button
            type="button"
            onClick={() => setUserMenuOpen((o) => !o)}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-xl hover:bg-white/5 transition-all duration-150 group"
          >
            {/* Avatar */}
            <div className="w-7 h-7 rounded-full bg-indigo-600/40 flex items-center justify-center shrink-0 text-xs font-semibold text-indigo-300">
              {initials || '?'}
            </div>
            <div className="flex-1 min-w-0 text-left">
              <p className="text-white/80 text-xs font-medium truncate leading-none">
                {userDisplayName ?? 'You'}
              </p>
              <p className="text-white/30 text-[10px] truncate mt-0.5">{userEmail}</p>
            </div>
            <ChevronDown
              size={14}
              className={clsx(
                'text-white/30 transition-transform duration-200',
                userMenuOpen && 'rotate-180'
              )}
            />
          </button>

          {/* Dropdown */}
          {userMenuOpen && (
            <div className="absolute bottom-full left-0 right-0 mb-1 bg-[#1a1a2e] border border-white/10 rounded-xl overflow-hidden shadow-xl shadow-black/40">
              {isPlatformAdmin && (
                <div className="px-3 py-2 border-b border-white/5">
                  <span className="flex items-center gap-1.5 text-xs text-violet-400">
                    <Shield size={11} /> Platform Admin
                  </span>
                </div>
              )}
              <button
                type="button"
                onClick={() => { setUserMenuOpen(false); onSignOut(); }}
                className="w-full flex items-center gap-2.5 px-3 py-2.5 text-sm text-white/60 hover:text-white hover:bg-white/5 transition-colors"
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
