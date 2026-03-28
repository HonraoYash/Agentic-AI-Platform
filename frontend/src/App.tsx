import { useState, useEffect } from 'react';
import Sidebar from './components/Sidebar';
import ConversationsPanel from './components/ConversationsPanel';
import ChatInterface from './components/ChatInterface';
import CreateAgent from './components/CreateAgent';
import CreateTool from './components/CreateTool';
import RecipeBuilder from './components/RecipeBuilder';
import { agentsAPI } from './services/api';
import { conversationStorage } from './services/conversationStorage';
import type { TabId, Agent, Conversation } from './types';

function App() {
  const [activeTab, setActiveTab] = useState<TabId>('chat');
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [currentConversationId, setCurrentConversationId] = useState<string | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    void loadAgents();
    void loadConversations();
    const interval = setInterval(() => { void loadAgents(); }, 30000);
    return () => clearInterval(interval);
  }, []);

  const loadAgents = async () => {
    try {
      const response = await agentsAPI.getActive();
      setAgents(response.data);
    } catch (error) {
      console.error('Error loading agents:', error);
    } finally {
      setLoading(false);
    }
  };

  const loadConversations = async () => {
    try {
      const all = await conversationStorage.loadAll();
      setConversations(all);
      const savedCurrentId = conversationStorage.getCurrent();
      if (savedCurrentId && all.find((c) => c.id === savedCurrentId)) {
        setCurrentConversationId(savedCurrentId);
      }
    } catch (error) {
      console.error('Error loading conversations:', error);
    }
  };

  const handleNewConversation = async (agentId: number) => {
    const agent = agents.find((a) => a.id === agentId);
    if (!agent) return;
    try {
      const newConversation = await conversationStorage.create(agentId, agent.name);
      setConversations((prev) => [newConversation, ...prev]);
      setCurrentConversationId(newConversation.id);
      conversationStorage.setCurrent(newConversation.id);
    } catch (error) {
      console.error('Error creating conversation:', error);
    }
  };

  const handleConversationSelect = (conversationId: string) => {
    setCurrentConversationId(conversationId);
    conversationStorage.setCurrent(conversationId);
  };

  const handleDeleteConversation = async (conversationId: string) => {
    await conversationStorage.delete(conversationId);
    setConversations((prev) => {
      const remaining = prev.filter((conv) => conv.id !== conversationId);
      if (currentConversationId === conversationId) {
        const nextId = remaining.length > 0 ? remaining[0].id : null;
        setCurrentConversationId(nextId);
        if (nextId) {
          conversationStorage.setCurrent(nextId);
        } else {
          conversationStorage.clearCurrent();
        }
      }
      return remaining;
    });
  };

  const handleMessageUpdate = (updatedConversation: Conversation) => {
    setConversations((prev) => {
      const updated = prev.map((conv) =>
        conv.id === updatedConversation.id ? updatedConversation : conv,
      );
      return updated.sort(
        (a, b) => new Date(b.updatedAt).getTime() - new Date(a.updatedAt).getTime(),
      );
    });
  };

  const currentConversation = conversations.find((c) => c.id === currentConversationId);
  const currentAgent = currentConversation
    ? agents.find((a) => a.id === currentConversation.agentId) ?? null
    : null;

  const renderContent = () => {
    switch (activeTab) {
      case 'chat':
        return (
          <>
            <ConversationsPanel
              conversations={conversations}
              currentConversationId={currentConversationId}
              onConversationSelect={handleConversationSelect}
              onNewConversation={(id) => { void handleNewConversation(id); }}
              onDeleteConversation={(id) => { void handleDeleteConversation(id); }}
              agents={agents}
              loading={loading}
            />
            <ChatInterface
              conversation={currentConversation}
              agent={currentAgent}
              onMessageUpdate={handleMessageUpdate}
            />
          </>
        );
      case 'agent':
        return (
          <CreateAgent
            onAgentCreated={() => {
              void loadAgents();
            }}
          />
        );
      case 'tool':
        return <CreateTool />;
      case 'recipe':
        return <RecipeBuilder />;
      default:
        return null;
    }
  };

  return (
    <div className="flex h-screen bg-gray-900 text-white">
      <Sidebar activeTab={activeTab} onTabChange={setActiveTab} />
      {renderContent()}
    </div>
  );
}

export default App;
