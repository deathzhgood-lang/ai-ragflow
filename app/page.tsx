"use client";

import { ChangeEvent, DragEvent, FormEvent, ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";

function apiBase() {
  // Authentication uses an HttpOnly, SameSite cookie. API calls must therefore
  // stay on the page origin and pass through the Worker proxy; using localhost
  // for the UI and 127.0.0.1 for the API makes browsers treat them as different
  // sites and silently drops the authenticated session.
  return "";
}

type Health = {
  status: string;
  llm_configured: boolean;
  llm_local: boolean;
  embedding_mode: "api" | "bge-m3" | "hash";
  llm_model: string;
  embedding_model: string;
  embedding_profile: string;
  reranker_enabled: boolean;
  reranker_model?: string;
  query_rewrite_enabled: boolean;
  adaptive_top_k_enabled: boolean;
  retrieval_mode: string;
  ocr_enabled: boolean;
  ocr_engine_available: boolean;
  table_extraction_enabled: boolean;
  auth_enabled: boolean;
};

type QueryPlan = {
  route: "exact" | "factual" | "comparison" | "multi_hop" | "broad";
  top_k: number;
  candidate_limit: number;
  use_query_rewrite: boolean;
  reason: string;
};

type RouterDecision = {
  intent: "knowledge_query" | "document_summary" | "casual_chat";
  confidence: number;
  reason: string;
  workflow: string[];
  domain: "api" | "troubleshooting" | "technical" | "product" | "general";
  answer_template: "technical" | "troubleshooting" | "process" | "summary" | "general";
  recommended_space_types: string[];
};

type IndexJob = {
  id: string;
  status: "queued" | "running" | "completed" | "failed";
  progress: number;
  error?: string;
};

type DocumentItem = {
  id: string;
  space_id?: string;
  space_name?: string;
  name: string;
  file_type: string;
  size_bytes: number;
  status: string;
  permission: "viewer" | "editor" | "admin";
  page_count: number;
  chunk_count: number;
  embedding_profile: string;
  warnings: string[];
  document_version?: string;
  author?: string;
  source_updated_at?: string;
  tags: string[];
  lifecycle_status: "active" | "deprecated" | "archived";
  created_at: string;
};

type KnowledgeSpace = {
  id: string;
  name: string;
  slug: string;
  type: string;
  description: string;
  visibility: string;
  status: string;
  document_count: number;
  chunk_count: number;
  last_document_at?: string;
  created_at: string;
  updated_at: string;
  permission: "viewer" | "editor" | "admin";
};

type User = {
  id: string;
  tenant_id: string;
  email?: string;
  display_name: string;
  role: "viewer" | "editor" | "admin";
  status: "active" | "disabled";
  must_change_password: boolean;
  last_login_at?: string;
  created_at: string;
  updated_at: string;
};

type AuthSession = { user: User; expires_at: string };

type Invitation = {
  id: string;
  tenant_id: string;
  email: string;
  display_name: string;
  role: User["role"];
  expires_at: string;
  accepted_at?: string;
  created_by: string;
  created_at: string;
  token?: string;
};

type SpacePermission = {
  space_id: string;
  tenant_id: string;
  subject_type: "user" | "role";
  subject_id: string;
  permission: "viewer" | "editor" | "admin";
  created_by: string;
  created_at: string;
};

type Chunk = {
  id: string;
  index: number;
  heading?: string;
  page_start?: number;
  page_end?: number;
  char_count: number;
  content: string;
};

type Source = {
  chunk_id: string;
  document_id: string;
  document_name: string;
  chunk_index: number;
  heading?: string;
  page_start?: number;
  page_end?: number;
  content: string;
  score: number;
  semantic_score: number;
  keyword_score: number;
  rerank_score?: number | null;
  space_id?: string;
  space_name?: string;
  document_version?: string;
  author?: string;
  source_updated_at?: string;
  lifecycle_status?: string;
};

type ChatTurn = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: Source[];
  grounded?: boolean;
  mode?: string;
  elapsed_ms?: number;
  router?: RouterDecision;
};

type ConversationSummary = {
  id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
};

type ConversationDetail = ConversationSummary & {
  messages: ChatTurn[];
};

type Tab = "overview" | "chat" | "library" | "search" | "members";

const DEMO_QUESTIONS = [
  "RAG 与模型微调有什么本质区别，应该如何选择？",
  "Transformer 为什么能并行处理序列？",
  "AI 智能体如何防止提示注入和越权操作？",
  "大模型项目从 PoC 到生产需要哪些技术栈？",
];

const CHAT_STORAGE_KEY = "knowledge-flow-chat-v1";

function routerLabel(intent?: RouterDecision["intent"]) {
  if (intent === "document_summary") return "文档总结";
  if (intent === "casual_chat") return "普通聊天";
  return "知识查询";
}

function domainLabel(domain?: RouterDecision["domain"]) {
  if (domain === "api") return "API 查询";
  if (domain === "troubleshooting") return "故障排查";
  if (domain === "technical") return "技术方案";
  if (domain === "product") return "产品流程";
  return "通用知识";
}

function persistedTurns(turns: ChatTurn[]) {
  return turns.slice(-20).map((turn) => ({
    ...turn,
    sources: turn.sources?.slice(0, 6).map((source) => ({
      ...source,
      content: source.content.slice(0, 1800),
    })),
  }));
}

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${apiBase()}${path}`, {
    ...init,
    credentials: "include",
  });
  if (!response.ok) {
    let message = `请求失败（${response.status}）`;
    try {
      const body = await response.json();
      message = body.detail || message;
    } catch {
      // Keep the HTTP status message when the body is not JSON.
    }
    if (response.status === 401 && !path.startsWith("/api/auth/")) {
      window.dispatchEvent(new Event("rag-auth-expired"));
    }
    throw new Error(message);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function formatDate(value: string) {
  return new Intl.DateTimeFormat("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }).format(new Date(value));
}

function safeScore(value: number | null | undefined) {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

function scoreWidth(value: number | null | undefined) {
  return `${Math.max(0, Math.min(100, safeScore(value) * 100))}%`;
}

function locationLabel(source: Pick<Source, "page_start" | "page_end" | "chunk_index">) {
  if (source.page_start) {
    return source.page_end && source.page_end !== source.page_start
      ? `第 ${source.page_start}–${source.page_end} 页`
      : `第 ${source.page_start} 页`;
  }
  return `切块 ${source.chunk_index + 1}`;
}

function Icon({ children }: { children: ReactNode }) {
  return <span className="icon" aria-hidden="true">{children}</span>;
}

function AppLogo() {
  return (
    <div className="brand-mark" aria-hidden="true">
      <span />
      <span />
      <span />
    </div>
  );
}

function AnswerText({ text, sources, onSource }: { text: string; sources: Source[]; onSource: (source: Source) => void }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <div className="answer-text">
      {parts.map((part, index) => {
        const match = part.match(/^\[(\d+)\]$/);
        if (match) {
          const source = sources[Number(match[1]) - 1];
          return source ? (
            <button key={`${part}-${index}`} className="citation" onClick={() => onSource(source)} aria-label={`查看来源 ${match[1]}`}>
              {match[1]}
            </button>
          ) : <span key={`${part}-${index}`}>{part}</span>;
        }
        return <span key={`${part}-${index}`}>{part}</span>;
      })}
    </div>
  );
}

export default function Home() {
  const [currentUser, setCurrentUser] = useState<User | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const [loginEmail, setLoginEmail] = useState("");
  const [loginPassword, setLoginPassword] = useState("");
  const [authSubmitting, setAuthSubmitting] = useState(false);
  const [authError, setAuthError] = useState("");
  const [invitationToken, setInvitationToken] = useState("");
  const [inviteDisplayName, setInviteDisplayName] = useState("");
  const [invitePassword, setInvitePassword] = useState("");
  const [members, setMembers] = useState<User[]>([]);
  const [invitations, setInvitations] = useState<Invitation[]>([]);
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteName, setInviteName] = useState("");
  const [inviteRole, setInviteRole] = useState<User["role"]>("viewer");
  const [createdInviteUrl, setCreatedInviteUrl] = useState("");
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [passwordError, setPasswordError] = useState("");
  const [passwordSubmitting, setPasswordSubmitting] = useState(false);
  const [tab, setTab] = useState<Tab>("overview");
  const [health, setHealth] = useState<Health | null>(null);
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [spaces, setSpaces] = useState<KnowledgeSpace[]>([]);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [activeConversationId, setActiveConversationId] = useState("");
  const [historyReady, setHistoryReady] = useState(false);
  const [chatDocumentId, setChatDocumentId] = useState("");
  const [chatSpaceId, setChatSpaceId] = useState("");
  const [librarySpaceId, setLibrarySpaceId] = useState("");
  const [searchSpaceId, setSearchSpaceId] = useState("");
  const [uploadSpaceId, setUploadSpaceId] = useState("");
  const [documentVersion, setDocumentVersion] = useState("v1.0");
  const [documentAuthor, setDocumentAuthor] = useState("");
  const [documentTags, setDocumentTags] = useState("");
  const [sourceUpdatedAt, setSourceUpdatedAt] = useState("");
  const [newSpaceName, setNewSpaceName] = useState("");
  const [newSpaceDescription, setNewSpaceDescription] = useState("");
  const [creatingSpace, setCreatingSpace] = useState(false);
  const [permissionSpace, setPermissionSpace] = useState<KnowledgeSpace | null>(null);
  const [spacePermissions, setSpacePermissions] = useState<SpacePermission[]>([]);
  const [permissionSubject, setPermissionSubject] = useState("");
  const [permissionLevel, setPermissionLevel] = useState<SpacePermission["permission"]>("viewer");
  const [backendError, setBackendError] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [chatting, setChatting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [selectedSource, setSelectedSource] = useState<Source | null>(null);
  const [selectedDocument, setSelectedDocument] = useState<DocumentItem | null>(null);
  const [chunks, setChunks] = useState<Chunk[]>([]);
  const [chunksLoading, setChunksLoading] = useState(false);
  const [searchQuery, setSearchQuery] = useState("RAG 和模型微调应该如何选择？");
  const [searchResults, setSearchResults] = useState<Source[]>([]);
  const [searchPlan, setSearchPlan] = useState<QueryPlan | null>(null);
  const [searching, setSearching] = useState(false);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const chatEnd = useRef<HTMLDivElement>(null);

  const notify = useCallback((message: string) => {
    setToast(message);
    window.setTimeout(() => setToast(null), 3600);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const [nextHealth, nextDocuments, nextSpaces] = await Promise.all([
        api<Health>("/api/health"),
        api<DocumentItem[]>("/api/documents"),
        api<KnowledgeSpace[]>("/api/knowledge-spaces"),
      ]);
      setHealth(nextHealth);
      setDocuments(nextDocuments);
      setSpaces(nextSpaces);
      setUploadSpaceId((current) => current || nextSpaces[0]?.id || "");
      setBackendError(null);
    } catch (error) {
      const message = error instanceof Error ? error.message : "未知错误";
      setBackendError(message);
      notify(`无法连接后端：${message}`);
    }
  }, [notify]);

  const refreshConversations = useCallback(async () => {
    const items = await api<ConversationSummary[]>("/api/conversations");
    setConversations(items);
    return items;
  }, []);

  const openConversation = useCallback(async (conversationId: string) => {
    if (!conversationId) {
      setActiveConversationId("");
      setTurns([]);
      setSelectedSource(null);
      return;
    }
    const conversation = await api<ConversationDetail>(
      `/api/conversations/${conversationId}`,
    );
    setActiveConversationId(conversation.id);
    setTurns(conversation.messages.slice(-100));
    const latestSources = [...conversation.messages]
      .reverse()
      .find((message) => message.sources?.length)?.sources;
    setSelectedSource(latestSources?.[0] || null);
  }, []);

  useEffect(() => {
    void (async () => {
      const token = new URLSearchParams(window.location.search).get("invite") || "";
      if (token) setInvitationToken(token);
      try {
        setCurrentUser(await api<User>("/api/auth/me"));
      } catch {
        setCurrentUser(null);
      } finally {
        setAuthReady(true);
      }
    })();
  }, []);
  useEffect(() => {
    const handleExpired = () => {
      setCurrentUser(null);
      setAuthError("登录会话已失效，请重新登录。");
    };
    window.addEventListener("rag-auth-expired", handleExpired);
    return () => window.removeEventListener("rag-auth-expired", handleExpired);
  }, []);
  useEffect(() => {
    if (!currentUser) return;
    void refresh();
  }, [currentUser, refresh]);
  useEffect(() => {
    if (!currentUser) return;
    void (async () => {
      try {
        const items = await refreshConversations();
        if (items.length) {
          await openConversation(items[0].id);
          return;
        }
        const saved = window.localStorage.getItem(CHAT_STORAGE_KEY);
        if (saved) {
          const payload = JSON.parse(saved) as {
            turns?: ChatTurn[];
            chatDocumentId?: string;
          };
          if (Array.isArray(payload.turns)) setTurns(payload.turns.slice(-20));
          if (typeof payload.chatDocumentId === "string") {
            setChatDocumentId(payload.chatDocumentId);
          }
        }
      } catch {
        window.localStorage.removeItem(CHAT_STORAGE_KEY);
      } finally {
        setHistoryReady(true);
      }
    })();
  }, [currentUser, openConversation, refreshConversations]);
  useEffect(() => {
    if (!historyReady) return;
    try {
      window.localStorage.setItem(
        CHAT_STORAGE_KEY,
        JSON.stringify({
          turns: persistedTurns(turns),
          chatDocumentId,
          activeConversationId,
        }),
      );
    } catch {
      // Storage quota errors should not interrupt the active conversation.
    }
  }, [turns, chatDocumentId, activeConversationId, historyReady]);
  useEffect(() => {
    if (
      chatDocumentId
      && documents.length
      && !documents.some(
        (document) => document.id === chatDocumentId
          && (!chatSpaceId || document.space_id === chatSpaceId),
      )
    ) {
      setChatDocumentId("");
    }
  }, [chatDocumentId, chatSpaceId, documents]);
  useEffect(() => { chatEnd.current?.scrollIntoView({ behavior: "smooth" }); }, [turns, chatting]);

  const totalChunks = useMemo(() => documents.reduce((sum, item) => sum + item.chunk_count, 0), [documents]);
  const visibleDocuments = useMemo(
    () => librarySpaceId
      ? documents.filter((document) => document.space_id === librarySpaceId)
      : documents,
    [documents, librarySpaceId],
  );
  const chatDocuments = useMemo(
    () => chatSpaceId
      ? documents.filter((document) => document.space_id === chatSpaceId)
      : documents,
    [documents, chatSpaceId],
  );

  const waitForJob = async (jobId: string) => {
    const deadline = Date.now() + 10 * 60 * 1000;
    while (Date.now() < deadline) {
      const job = await api<IndexJob>(`/api/jobs/${jobId}`);
      if (job.status === "completed") return;
      if (job.status === "failed") throw new Error(job.error || "后台索引失败");
      await new Promise((resolve) => window.setTimeout(resolve, 800));
    }
    throw new Error("后台索引超时，请在任务接口中检查状态");
  };

  const uploadFiles = async (files: File[]) => {
    const accepted = files.filter((file) => /\.(pdf|docx|md|markdown|txt)$/i.test(file.name));
    if (!accepted.length) {
      notify("请选择 PDF、DOCX、Markdown 或 TXT 文件");
      return;
    }
    setUploading(true);
    let success = 0;
    try {
      const jobIds: string[] = [];
      for (const file of accepted) {
        const form = new FormData();
        form.append("file", file);
        if (uploadSpaceId) form.append("space_id", uploadSpaceId);
        if (documentVersion.trim()) form.append("document_version", documentVersion.trim());
        if (documentAuthor.trim()) form.append("author", documentAuthor.trim());
        if (documentTags.trim()) form.append("tags", documentTags.trim());
        if (sourceUpdatedAt) form.append("source_updated_at", sourceUpdatedAt);
        const job = await api<IndexJob>("/api/documents/background", { method: "POST", body: form });
        jobIds.push(job.id);
      }
      await Promise.all(jobIds.map(waitForJob));
      success = jobIds.length;
      await refresh();
      notify(`已完成 ${success} 个文档的解析、切块与索引`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "文档处理失败");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const onFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    void uploadFiles(Array.from(event.target.files || []));
  };

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setDragging(false);
    void uploadFiles(Array.from(event.dataTransfer.files));
  };

  const loadDemo = async () => {
    setUploading(true);
    try {
      await api<DocumentItem>("/api/demo/load", { method: "POST" });
      await refresh();
      notify("演示知识已载入，可以开始提问");
      setTab("chat");
    } catch (error) {
      notify(error instanceof Error ? error.message : "载入失败");
    } finally {
      setUploading(false);
    }
  };

  const createKnowledgeSpace = async (event: FormEvent) => {
    event.preventDefault();
    if (!newSpaceName.trim() || creatingSpace) return;
    setCreatingSpace(true);
    try {
      const created = await api<KnowledgeSpace>("/api/knowledge-spaces", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newSpaceName.trim(),
          type: "engineering",
          description: newSpaceDescription.trim(),
          visibility: "restricted",
        }),
      });
      setNewSpaceName("");
      setNewSpaceDescription("");
      setUploadSpaceId(created.id);
      await refresh();
      notify(`知识域“${created.name}”已创建`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "知识域创建失败");
    } finally {
      setCreatingSpace(false);
    }
  };

  const openPermissions = async (space: KnowledgeSpace) => {
    await loadMembers();
    setPermissionSpace(space);
    setSpacePermissions([]);
    try {
      setSpacePermissions(
        await api<SpacePermission[]>(`/api/knowledge-spaces/${space.id}/permissions`),
      );
    } catch (error) {
      setPermissionSpace(null);
      notify(error instanceof Error ? error.message : "权限读取失败");
    }
  };

  const grantSpacePermission = async (event: FormEvent) => {
    event.preventDefault();
    if (!permissionSpace || !permissionSubject.trim()) return;
    try {
      await api<SpacePermission>(`/api/knowledge-spaces/${permissionSpace.id}/permissions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          subject_type: "user",
          subject_id: permissionSubject.trim(),
          permission: permissionLevel,
        }),
      });
      setPermissionSubject("");
      setSpacePermissions(
        await api<SpacePermission[]>(`/api/knowledge-spaces/${permissionSpace.id}/permissions`),
      );
      notify("知识域权限已更新");
    } catch (error) {
      notify(error instanceof Error ? error.message : "权限更新失败");
    }
  };

  const revokeSpacePermission = async (permission: SpacePermission) => {
    if (!permissionSpace) return;
    try {
      const query = new URLSearchParams({
        subject_type: permission.subject_type,
        subject_id: permission.subject_id,
      });
      await api(`/api/knowledge-spaces/${permissionSpace.id}/permissions?${query}`, {
        method: "DELETE",
      });
      setSpacePermissions((items) => items.filter((item) => !(
        item.subject_type === permission.subject_type
        && item.subject_id === permission.subject_id
      )));
      notify("权限已撤销");
    } catch (error) {
      notify(error instanceof Error ? error.message : "权限撤销失败");
    }
  };

  const deleteDocument = async (document: DocumentItem) => {
    if (!window.confirm(`确定删除“${document.name}”及其全部切块吗？`)) return;
    try {
      await api(`/api/documents/${document.id}`, { method: "DELETE" });
      if (selectedDocument?.id === document.id) setSelectedDocument(null);
      await refresh();
      notify("文档已从知识库移除");
    } catch (error) {
      notify(error instanceof Error ? error.message : "删除失败");
    }
  };

  const inspectDocument = async (document: DocumentItem) => {
    setSelectedDocument(document);
    setChunks([]);
    setChunksLoading(true);
    try {
      setChunks(await api<Chunk[]>(`/api/documents/${document.id}/chunks`));
    } catch (error) {
      notify(error instanceof Error ? error.message : "切块读取失败");
    } finally {
      setChunksLoading(false);
    }
  };

  const ask = async (value?: string) => {
    const content = (value ?? question).trim();
    if (!content || chatting) return;
    if (!health) {
      notify(backendError ? `后端尚未连接：${backendError}` : "后端尚未连接，请稍后重试");
      return;
    }
    const userTurn: ChatTurn = { id: crypto.randomUUID(), role: "user", content };
    const history = turns.slice(-6).map((turn) => ({ role: turn.role, content: turn.content }));
    setTurns((current) => [...current, userTurn]);
    setQuestion("");
    setChatting(true);
    try {
      const response = await api<{
        conversation_id: string;
        answer: string;
        sources: Source[];
        grounded: boolean;
        mode: string;
        elapsed_ms: number;
        router: RouterDecision;
      }>("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question: content,
          history,
          document_ids: chatDocumentId ? [chatDocumentId] : null,
          space_ids: chatSpaceId ? [chatSpaceId] : null,
          conversation_id: activeConversationId || null,
        }),
      });
      setActiveConversationId(response.conversation_id);
      setTurns((current) => [
        ...current,
        {
          id: crypto.randomUUID(),
          role: "assistant",
          content: response.answer,
          sources: response.sources,
          grounded: response.grounded,
          mode: response.mode,
          elapsed_ms: response.elapsed_ms,
          router: response.router,
        },
      ]);
      void refreshConversations();
      if (response.sources.length) setSelectedSource(response.sources[0]);
    } catch (error) {
      setTurns((current) => [...current, { id: crypto.randomUUID(), role: "assistant", content: error instanceof Error ? error.message : "回答生成失败", grounded: false }]);
    } finally {
      setChatting(false);
    }
  };

  const startNewConversation = () => {
    setActiveConversationId("");
    setTurns([]);
    setSelectedSource(null);
    setQuestion("");
  };

  const deleteCurrentConversation = async () => {
    if (!activeConversationId) {
      startNewConversation();
      window.localStorage.removeItem(CHAT_STORAGE_KEY);
      return;
    }
    if (!window.confirm("确定删除当前对话及全部历史消息吗？")) return;
    try {
      await api(`/api/conversations/${activeConversationId}`, {
        method: "DELETE",
      });
      startNewConversation();
      await refreshConversations();
      window.localStorage.removeItem(CHAT_STORAGE_KEY);
      notify("对话已删除");
    } catch (error) {
      notify(error instanceof Error ? error.message : "删除对话失败");
    }
  };

  const onAskSubmit = (event: FormEvent) => {
    event.preventDefault();
    void ask();
  };

  const runSearch = async (event?: FormEvent) => {
    event?.preventDefault();
    if (!searchQuery.trim() || searching) return;
    setSearching(true);
    try {
      const response = await api<{ results: Source[]; plan: QueryPlan }>("/api/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: searchQuery,
          space_ids: searchSpaceId ? [searchSpaceId] : null,
        }),
      });
      setSearchResults(response.results);
      setSearchPlan(response.plan);
    } catch (error) {
      notify(error instanceof Error ? error.message : "检索失败");
    } finally {
      setSearching(false);
    }
  };

  const signIn = async (event: FormEvent) => {
    event.preventDefault();
    if (authSubmitting) return;
    setAuthSubmitting(true);
    setAuthError("");
    try {
      const session = await api<AuthSession>("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email: loginEmail.trim(), password: loginPassword }),
      });
      setCurrentUser(session.user);
      setLoginPassword("");
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "登录失败");
    } finally {
      setAuthSubmitting(false);
    }
  };

  const acceptInvite = async (event: FormEvent) => {
    event.preventDefault();
    if (authSubmitting) return;
    setAuthSubmitting(true);
    setAuthError("");
    try {
      const session = await api<AuthSession>("/api/auth/accept-invitation", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          token: invitationToken,
          display_name: inviteDisplayName.trim() || null,
          password: invitePassword,
        }),
      });
      window.history.replaceState({}, "", window.location.pathname);
      setCurrentUser(session.user);
      setInvitationToken("");
      setInvitePassword("");
    } catch (error) {
      setAuthError(error instanceof Error ? error.message : "激活账号失败");
    } finally {
      setAuthSubmitting(false);
    }
  };

  const signOut = async () => {
    try {
      await api<void>("/api/auth/logout", { method: "POST" });
    } finally {
      setCurrentUser(null);
      setMembers([]);
      setInvitations([]);
      setDocuments([]);
      setSpaces([]);
      setTurns([]);
      setConversations([]);
      window.localStorage.removeItem(CHAT_STORAGE_KEY);
    }
  };

  const loadMembers = useCallback(async () => {
    if (currentUser?.role !== "admin") return;
    try {
      const [nextMembers, nextInvitations] = await Promise.all([
        api<User[]>("/api/admin/users"),
        api<Invitation[]>("/api/admin/invitations"),
      ]);
      setMembers(nextMembers);
      setInvitations(nextInvitations);
    } catch (error) {
      notify(error instanceof Error ? error.message : "成员信息读取失败");
    }
  }, [currentUser?.role, notify]);

  useEffect(() => {
    if (tab === "members") void loadMembers();
  }, [tab, loadMembers]);

  const createMemberInvitation = async (event: FormEvent) => {
    event.preventDefault();
    try {
      const invitation = await api<Invitation>("/api/admin/invitations", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          email: inviteEmail.trim(),
          display_name: inviteName.trim(),
          role: inviteRole,
        }),
      });
      const url = `${window.location.origin}${window.location.pathname}?invite=${invitation.token}`;
      setCreatedInviteUrl(url);
      setInviteEmail("");
      setInviteName("");
      await loadMembers();
      notify("邀请已创建，可复制链接发送给成员");
    } catch (error) {
      notify(error instanceof Error ? error.message : "邀请创建失败");
    }
  };

  const updateMemberRole = async (member: User, role: User["role"]) => {
    try {
      await api<User>(`/api/admin/users/${member.id}/role`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ role }),
      });
      await loadMembers();
      notify("成员角色已更新，该成员需要重新登录");
    } catch (error) {
      notify(error instanceof Error ? error.message : "角色更新失败");
    }
  };

  const toggleMemberStatus = async (member: User) => {
    const nextStatus = member.status === "active" ? "disabled" : "active";
    try {
      await api<User>(`/api/admin/users/${member.id}/status`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadMembers();
      notify(nextStatus === "active" ? "成员账号已启用" : "成员账号已停用");
    } catch (error) {
      notify(error instanceof Error ? error.message : "账号状态更新失败");
    }
  };

  const changePassword = async (event: FormEvent) => {
    event.preventDefault();
    setPasswordError("");
    if (newPassword !== confirmPassword) {
      setPasswordError("两次输入的新密码不一致。");
      return;
    }
    setPasswordSubmitting(true);
    try {
      const session = await api<AuthSession>("/api/auth/change-password", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentUser(session.user);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setPasswordOpen(false);
      notify("密码已更新，其他登录会话已失效");
    } catch (error) {
      setPasswordError(error instanceof Error ? error.message : "密码修改失败");
    } finally {
      setPasswordSubmitting(false);
    }
  };

  if (!authReady) {
    return <main className="auth-shell"><div className="auth-loading"><AppLogo /><span>正在验证企业身份…</span></div></main>;
  }

  if (!currentUser) {
    return (
      <main className="auth-shell">
        <section className="auth-intro">
          <div className="auth-brand"><AppLogo /><span>Enterprise Knowledge Copilot</span></div>
          <div className="eyebrow">SECURE ENTERPRISE KNOWLEDGE</div>
          <h1>让企业研发知识<br />安全地流向每个团队</h1>
          <p>统一检索技术规范、API 文档、故障记录与产品流程。所有回答均受知识域权限约束，并保留可审计引用。</p>
          <div className="auth-features">
            <span>知识域隔离</span><span>RBAC 权限</span><span>引用溯源</span><span>本地模型</span>
          </div>
        </section>
        <section className="auth-panel">
          <div className="auth-card">
            <div className="eyebrow">{invitationToken ? "ACCEPT INVITATION" : "MEMBER SIGN IN"}</div>
            <h2>{invitationToken ? "激活企业账号" : "登录知识工作台"}</h2>
            <p>{invitationToken ? "设置姓名和密码，完成后即可进入已授权的知识域。" : "账号由企业管理员邀请创建，不开放公共注册。"}</p>
            {invitationToken ? (
              <form onSubmit={acceptInvite}>
                <label>姓名<input value={inviteDisplayName} onChange={(event) => setInviteDisplayName(event.target.value)} placeholder="你的姓名" /></label>
                <label>设置密码<input type="password" value={invitePassword} onChange={(event) => setInvitePassword(event.target.value)} placeholder="至少 10 位，包含字母和数字" autoComplete="new-password" /></label>
                {authError && <div className="auth-error">{authError}</div>}
                <button className="primary-button" type="submit" disabled={authSubmitting || invitePassword.length < 10}>{authSubmitting ? "正在激活…" : "激活并进入系统"}</button>
                <button className="auth-link" type="button" onClick={() => { setInvitationToken(""); setAuthError(""); window.history.replaceState({}, "", window.location.pathname); }}>返回登录</button>
              </form>
            ) : (
              <form onSubmit={signIn}>
                <label>企业邮箱<input type="email" value={loginEmail} onChange={(event) => setLoginEmail(event.target.value)} placeholder="name@company.com" autoComplete="username" /></label>
                <label>密码<input type="password" value={loginPassword} onChange={(event) => setLoginPassword(event.target.value)} placeholder="输入密码" autoComplete="current-password" /></label>
                {authError && <div className="auth-error">{authError}</div>}
                <button className="primary-button" type="submit" disabled={authSubmitting || !loginEmail || !loginPassword}>{authSubmitting ? "正在登录…" : "安全登录"}</button>
              </form>
            )}
            <div className="auth-note">HttpOnly 会话 · 12 小时有效 · 连续失败自动限流</div>
          </div>
        </section>
      </main>
    );
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <button className="mobile-menu" onClick={() => setSidebarOpen((value) => !value)} aria-label="打开导航">☰</button>
        <div className="brand">
          <AppLogo />
          <div>
            <div className="brand-name">Enterprise Knowledge Copilot <span>AI RAG Platform</span></div>
            <div className="brand-subtitle">企业研发知识智能助手</div>
          </div>
        </div>
        <div className="system-status">
          <span className={`status-dot ${health ? "online" : ""}`} />
          {health ? "服务正常" : backendError ? "后端未连接" : "等待后端"}
          <span className="status-divider" />
          <span>{health?.llm_configured ? health.llm_model : health ? "原文摘录模式" : "正在检查服务"}</span>
          {!health && <button className="status-retry" onClick={() => void refresh()}>重试</button>}
        </div>
        <div className="account-menu">
          <span className="account-avatar">{currentUser.display_name.slice(0, 1).toUpperCase()}</span>
          <span className="account-copy"><strong>{currentUser.display_name}</strong><small>{currentUser.role}</small></span>
          <button onClick={() => setPasswordOpen(true)}>改密</button>
          <button onClick={() => void signOut()}>退出</button>
        </div>
      </header>

      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <nav aria-label="主导航">
          <button className={tab === "overview" ? "active" : ""} onClick={() => { setTab("overview"); setSidebarOpen(false); }}>
            <Icon>⌂</Icon><span>企业知识中心</span>
          </button>
          <button className={tab === "chat" ? "active" : ""} onClick={() => { setTab("chat"); setSidebarOpen(false); }}>
            <Icon>⌁</Icon><span>智能问答</span>
          </button>
          <button className={tab === "library" ? "active" : ""} onClick={() => { setTab("library"); setSidebarOpen(false); }}>
            <Icon>▤</Icon><span>知识域与文档</span><b>{documents.length}</b>
          </button>
          <button className={tab === "search" ? "active" : ""} onClick={() => { setTab("search"); setSidebarOpen(false); }}>
            <Icon>⌕</Icon><span>检索实验</span>
          </button>
          {currentUser.role === "admin" && <button className={tab === "members" ? "active" : ""} onClick={() => { setTab("members"); setSidebarOpen(false); }}>
            <Icon>◎</Icon><span>成员与权限</span><b>{members.length || ""}</b>
          </button>}
        </nav>
        <div className="sidebar-summary">
          <div className="eyebrow">ENTERPRISE KNOWLEDGE</div>
          <div className="summary-row"><strong>{spaces.length}</strong><span>个知识域</span></div>
          <div className="summary-row"><strong>{documents.length}</strong><span>份文档</span></div>
          <div className="summary-row"><strong>{totalChunks}</strong><span>个语义切块</span></div>
          <div className="summary-rule" />
          <p>向量：{health?.embedding_mode === "bge-m3" ? "BGE-M3 本地语义向量" : health?.embedding_mode === "api" ? health.embedding_model : "轻量哈希向量"}</p>
          <p>重排：{health?.reranker_enabled ? "BGE 交叉编码重排" : "未启用"}</p>
          <p>文档：{health?.ocr_enabled ? `OCR ${health.ocr_engine_available ? "就绪" : "待安装引擎"}` : "OCR 未启用"} · {health?.table_extraction_enabled ? "表格结构识别" : "纯文本表格"}</p>
          <p>生成：{health?.llm_local ? "Qwen3.5 本地推理" : health?.llm_configured ? "大模型 API" : "证据摘录演示"}</p>
        </div>
        <div className="sidebar-footer">
          <span>Enterprise Copilot v3.1</span>
          <span className="kbd">知识截至 2026.07</span>
        </div>
      </aside>

      <section className="workspace">
        {tab === "overview" && (
          <div className="page-content knowledge-overview">
            <div className="section-head enterprise-hero">
              <div>
                <div className="eyebrow">ENTERPRISE KNOWLEDGE COPILOT</div>
                <h1>让研发知识可检索、可追溯、可复用</h1>
                <p>统一管理技术文档、API 规范、故障记录与产品知识，并通过限定知识域的 RAG 链路提供可审计回答。</p>
              </div>
              <button className="primary-button" onClick={() => setTab("chat")}>进入智能问答 →</button>
            </div>

            <div className="enterprise-kpis">
              <article><span>知识域</span><strong>{spaces.length}</strong><small>按团队与业务边界管理</small></article>
              <article><span>企业文档</span><strong>{documents.length}</strong><small>版本与来源元数据完整</small></article>
              <article><span>可检索切块</span><strong>{totalChunks}</strong><small>标题感知的结构化索引</small></article>
              <article><span>服务状态</span><strong>{health ? "在线" : "检查中"}</strong><small>FastAPI 与本地模型链路</small></article>
            </div>

            <div className="overview-grid">
              <section className="space-section">
                <div className="overview-title"><div><div className="eyebrow">KNOWLEDGE SPACES</div><h2>企业知识域</h2></div><span>{spaces.length} 个空间</span></div>
                <div className="space-grid">
                  {spaces.map((space) => (
                    <article key={space.id} className="space-card">
                      <button className="space-card-main" onClick={() => { setLibrarySpaceId(space.id); setTab("library"); }}>
                        <div className="space-card-top"><span className={`space-type ${space.type}`}>{space.type}</span><b>{space.visibility === "restricted" ? "内部" : "公开"} · {space.permission}</b></div>
                        <h3>{space.name}</h3>
                        <p>{space.description || "企业研发知识与可审计文档集合"}</p>
                        <div className="space-counts"><strong>{space.document_count}</strong><span>份文档</span><strong>{space.chunk_count}</strong><span>个切块</span></div>
                      </button>
                      {space.permission === "admin" && currentUser.role === "admin" && <button className="space-permission-button" onClick={() => void openPermissions(space)}>管理权限</button>}
                    </article>
                  ))}
                </div>
              </section>

              {currentUser.role !== "viewer" ? <form className="create-space-card" onSubmit={createKnowledgeSpace}>
                <div className="eyebrow">NEW SPACE</div>
                <h2>创建知识域</h2>
                <p>将不同团队或业务资料隔离管理，问答时只检索授权且相关的知识集合。</p>
                <label>知识域名称<input value={newSpaceName} onChange={(event) => setNewSpaceName(event.target.value)} placeholder="例如：backend-docs" maxLength={80} /></label>
                <label>用途说明<textarea value={newSpaceDescription} onChange={(event) => setNewSpaceDescription(event.target.value)} placeholder="后端接口规范、部署手册与故障处理记录" rows={3} maxLength={500} /></label>
                <button className="primary-button" type="submit" disabled={!newSpaceName.trim() || creatingSpace}>{creatingSpace ? "正在创建…" : "创建企业知识域"}</button>
              </form> : <div className="create-space-card read-only-card"><div className="eyebrow">READ ONLY</div><h2>只读访问</h2><p>你可以检索和阅读已授权知识域。如需上传文档或创建知识域，请联系管理员调整角色。</p></div>}
            </div>
          </div>
        )}

        {tab === "chat" && (
          <div className="chat-layout">
            <section className="chat-panel">
              <div className="section-head chat-head">
                <div>
                  <div className="eyebrow">ENTERPRISE KNOWLEDGE ASSISTANT</div>
                  <h1>从企业知识中获得可验证答案</h1>
                </div>
                <div className="conversation-controls">
                  <select
                    value={activeConversationId}
                    onChange={(event) => void openConversation(event.target.value)}
                    disabled={chatting}
                    aria-label="历史会话"
                  >
                    <option value="">新对话</option>
                    {conversations.map((conversation) => (
                      <option key={conversation.id} value={conversation.id}>
                        {conversation.title} · {conversation.message_count} 条
                      </option>
                    ))}
                  </select>
                  <button
                    className="ghost-button"
                    onClick={startNewConversation}
                    disabled={chatting}
                  >
                    新对话
                  </button>
                  {turns.length > 0 && (
                    <button
                      className="ghost-button danger-ghost"
                      onClick={() => void deleteCurrentConversation()}
                      disabled={chatting}
                    >
                      删除对话
                    </button>
                  )}
                </div>
              </div>

              <div className="conversation">
                {turns.length === 0 ? (
                  <div className="welcome-state">
                    <div className="welcome-orbit"><AppLogo /></div>
                    <h2>{documents.length ? "人工智能知识已就绪" : "建立你的 AI 专家知识库"}</h2>
                    <p>{documents.length ? "从机器学习到智能体工程，回答均基于已核验知识并附带证据。" : "上传人工智能资料，体验解析、切块、检索与带引用回答的完整流程。"}</p>
                    {!documents.length ? (
                      <div className="welcome-actions">
                        <button className="primary-button" onClick={loadDemo} disabled={uploading}><Icon>＋</Icon>{uploading ? "正在建立索引…" : "载入演示知识"}</button>
                        <button className="secondary-button" onClick={() => setTab("library")}><Icon>⇧</Icon>上传我的文档</button>
                      </div>
                    ) : (
                      <div className="question-grid">
                        {DEMO_QUESTIONS.map((item) => <button key={item} onClick={() => void ask(item)}>{item}<span>↗</span></button>)}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="turn-list">
                    {turns.map((turn) => (
                      <article key={turn.id} className={`turn ${turn.role}`}>
                        <div className="avatar">{turn.role === "user" ? "你" : <AppLogo />}</div>
                        <div className="turn-body">
                          <div className="turn-label">{turn.role === "user" ? "你的问题" : "AI 专家回答"}</div>
                          {turn.role === "assistant" ? (
                            <AnswerText text={turn.content} sources={turn.sources || []} onSource={setSelectedSource} />
                          ) : <div className="answer-text">{turn.content}</div>}
                          {turn.role === "assistant" && (
                            <div className="answer-meta">
                              {turn.router?.intent === "casual_chat" ? (
                                <span className="router-casual">普通聊天 · 未访问知识库</span>
                              ) : (
                                <span className={turn.grounded ? "grounded" : "ungrounded"}>
                                  {turn.grounded ? "✓ 已通过知识库校验" : "! 证据不足"}
                                </span>
                              )}
                              {turn.router && (
                                <span
                                  className={`router-badge ${turn.router.intent}`}
                                  title={turn.router.reason}
                                >
                                  {routerLabel(turn.router.intent)}
                                </span>
                              )}
                              {turn.router?.intent === "knowledge_query" && (
                                <span className={`domain-badge ${turn.router.domain}`} title={turn.router.reason}>
                                  {domainLabel(turn.router.domain)}
                                </span>
                              )}
                              {turn.sources?.length ? <span>{turn.sources.length} 条引用</span> : null}
                              {turn.elapsed_ms ? <span>{(turn.elapsed_ms / 1000).toFixed(2)} s</span> : null}
                              {turn.mode === "extractive-demo" ? <span>未调用大模型</span> : null}
                            </div>
                          )}
                        </div>
                      </article>
                    ))}
                    {chatting && (
                      <article className="turn assistant loading-turn">
                        <div className="avatar"><AppLogo /></div>
                        <div className="turn-body"><div className="turn-label">正在判断意图并执行工作流</div><div className="thinking"><i /><i /><i /></div></div>
                      </article>
                    )}
                    <div ref={chatEnd} />
                  </div>
                )}
              </div>

              <form className="composer" onSubmit={onAskSubmit}>
                <div className="composer-scope">
                  <label htmlFor="chat-space-scope">知识域</label>
                  <select
                    id="chat-space-scope"
                    value={chatSpaceId}
                    onChange={(event) => { setChatSpaceId(event.target.value); setChatDocumentId(""); }}
                    disabled={chatting || !spaces.length}
                  >
                    <option value="">全部可访问知识域</option>
                    {spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
                  </select>
                  <label htmlFor="chat-document-scope">问答范围</label>
                  <select
                    id="chat-document-scope"
                    value={chatDocumentId}
                    onChange={(event) => setChatDocumentId(event.target.value)}
                    disabled={chatting || !documents.length}
                  >
                    <option value="">全部知识库</option>
                    {chatDocuments.map((document) => (
                      <option key={document.id} value={document.id}>{document.name}</option>
                    ))}
                  </select>
                  {chatDocumentId && <span>可直接输入“总结这份文档”</span>}
                </div>
                <textarea
                  value={question}
                  onChange={(event) => setQuestion(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      void ask();
                    }
                  }}
                  placeholder={
                    health
                      ? documents.length
                        ? "询问知识、总结所选文档，或直接和助手聊天…"
                        : "可以先普通聊天；知识查询前请载入文档"
                      : "等待后端服务连接"
                  }
                  disabled={!health || chatting}
                  rows={2}
                  aria-label="输入问题"
                />
                <button type="submit" disabled={!question.trim() || chatting || !health} aria-label="发送问题">↑</button>
                <div className="composer-note">
                  <span>Router Agent</span><span>•</span>
                  <span>{chatDocumentId ? "限定所选文档" : chatSpaceId ? "限定企业知识域" : "自动选择工作流"}</span>
                </div>
              </form>
            </section>

            <aside className="evidence-panel">
              <div className="evidence-head">
                <div><div className="eyebrow">SOURCE GROUNDING</div><h2>证据原文</h2></div>
                {selectedSource && <span className="score-pill">相关度 {Math.round(safeScore(selectedSource.score) * 100)}%</span>}
              </div>
              {selectedSource ? (
                <div className="evidence-content">
                  <div className="source-file">
                    <div className={`file-icon ${selectedSource.document_name.split(".").pop()?.toLowerCase() || "txt"}`}>{selectedSource.document_name.split(".").pop()?.toUpperCase()}</div>
                    <div><strong>{selectedSource.document_name}</strong><span>{locationLabel(selectedSource)}{selectedSource.heading ? ` · ${selectedSource.heading}` : ""}</span></div>
                  </div>
                  <div className="source-audit">
                    {selectedSource.space_name && <span>知识域：{selectedSource.space_name}</span>}
                    {selectedSource.document_version && <span>版本：{selectedSource.document_version}</span>}
                    {selectedSource.author && <span>作者：{selectedSource.author}</span>}
                    {selectedSource.source_updated_at && <span>源更新时间：{selectedSource.source_updated_at}</span>}
                  </div>
                  <blockquote>{selectedSource.content}</blockquote>
                  <div className="score-detail">
                    <div><span>综合相关度</span><b>{safeScore(selectedSource.score).toFixed(3)}</b><i><em style={{ width: scoreWidth(selectedSource.score) }} /></i></div>
                    <div><span>语义相似度</span><b>{safeScore(selectedSource.semantic_score).toFixed(3)}</b><i><em style={{ width: scoreWidth(selectedSource.semantic_score) }} /></i></div>
                    <div><span>关键词匹配</span><b>{safeScore(selectedSource.keyword_score).toFixed(3)}</b><i><em style={{ width: scoreWidth(selectedSource.keyword_score) }} /></i></div>
                    {typeof selectedSource.rerank_score === "number" && <div><span>重排相关度</span><b>{safeScore(selectedSource.rerank_score).toFixed(3)}</b><i><em style={{ width: scoreWidth(selectedSource.rerank_score) }} /></i></div>}
                  </div>
                </div>
              ) : (
                <div className="empty-evidence"><span>“</span><p>回答中的引用会在这里展示对应原文与检索分数。</p></div>
              )}
            </aside>
          </div>
        )}

        {tab === "library" && (
          <div className="page-content">
            <div className="section-head">
              <div><div className="eyebrow">ENTERPRISE KNOWLEDGE BASE</div><h1>知识域与文档</h1><p>按企业业务边界组织资料，并保留版本、作者、更新时间和标签，让回答来源可审计。</p></div>
              {currentUser.role !== "viewer" && <button className="secondary-button" onClick={loadDemo} disabled={uploading}><Icon>✦</Icon>载入演示文档</button>}
            </div>
            {currentUser.role !== "viewer" && <><div className="document-metadata-form">
              <label>所属知识域
                <select value={uploadSpaceId} onChange={(event) => setUploadSpaceId(event.target.value)}>
                  {spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
                </select>
              </label>
              <label>文档版本<input value={documentVersion} onChange={(event) => setDocumentVersion(event.target.value)} placeholder="v1.0" /></label>
              <label>作者 / 负责人<input value={documentAuthor} onChange={(event) => setDocumentAuthor(event.target.value)} placeholder="研发平台组" /></label>
              <label>源更新时间<input type="date" value={sourceUpdatedAt} onChange={(event) => setSourceUpdatedAt(event.target.value)} /></label>
              <label>标签<input value={documentTags} onChange={(event) => setDocumentTags(event.target.value)} placeholder="FastAPI, 部署, API" /></label>
            </div>
            <div
              className={`dropzone ${dragging ? "dragging" : ""}`}
              onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
              onDragLeave={() => setDragging(false)}
              onDrop={onDrop}
            >
              <input ref={fileInput} type="file" multiple accept=".pdf,.docx,.md,.markdown,.txt" onChange={onFileChange} />
              <div className="upload-symbol">⇧</div>
              <div><strong>{uploading ? "正在解析、切块并建立索引…" : "拖放文档到这里"}</strong><span>PDF · Word · Markdown · TXT，单文件最大 30 MB</span></div>
              <button className="primary-button" onClick={() => fileInput.current?.click()} disabled={uploading}>{uploading ? "处理中" : "选择文件"}</button>
              {uploading && <div className="upload-progress"><i /></div>}
            </div></>}

            <div className="library-toolbar">
              <h2>已索引文档 <span>{visibleDocuments.length}</span></h2>
              <div className="library-stats">
                <select value={librarySpaceId} onChange={(event) => setLibrarySpaceId(event.target.value)} aria-label="筛选知识域">
                  <option value="">全部知识域</option>
                  {spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
                </select>
                <span>{visibleDocuments.reduce((sum, item) => sum + item.chunk_count, 0)} 个切块</span>
                <span>{formatBytes(visibleDocuments.reduce((sum, item) => sum + item.size_bytes, 0))}</span>
              </div>
            </div>
            {visibleDocuments.length ? (
              <div className="document-list">
                {visibleDocuments.map((document) => (
                  <article key={document.id} className="document-card">
                    <button className="document-main" onClick={() => void inspectDocument(document)}>
                      <div className={`file-icon ${document.file_type}`}>{document.file_type.toUpperCase()}</div>
                      <div className="document-info">
                        <div className="document-title"><strong>{document.name}</strong><span className="ready-dot">已就绪</span></div>
                        <div className="document-meta">
                          {document.space_name && <><span className="document-space">{document.space_name}</span><span>·</span></>}
                          {document.document_version && <><span>{document.document_version}</span><span>·</span></>}
                          <span>{formatBytes(document.size_bytes)}</span><span>·</span>
                          {document.page_count > 0 && <><span>{document.page_count} 页</span><span>·</span></>}
                          <span>{document.chunk_count} 个切块</span><span>·</span><span>{formatDate(document.created_at)}</span>
                        </div>
                        {(document.author || document.tags?.length) && <div className="document-tags">
                          {document.author && <span>负责人：{document.author}</span>}
                          {document.tags?.map((tag) => <span key={tag}>#{tag}</span>)}
                        </div>}
                        {document.warnings.map((warning) => <div key={warning} className="warning-line">! {warning}</div>)}
                      </div>
                      <span className="inspect-label">检查切块 →</span>
                    </button>
                    {document.permission !== "viewer" && <button className="delete-button" onClick={() => void deleteDocument(document)} aria-label={`删除 ${document.name}`}>×</button>}
                  </article>
                ))}
              </div>
            ) : (
              <div className="empty-library"><div>▤</div><h3>AI 知识库还是空的</h3><p>上传论文、技术文档或 Markdown 专题知识开始构建。</p></div>
            )}
          </div>
        )}

        {tab === "search" && (
          <div className="page-content search-page">
            <div className="section-head">
              <div><div className="eyebrow">AI RETRIEVAL LAB</div><h1>检索实验</h1><p>直接检查 AI 技术问题召回了哪些知识切块，以及语义、关键词与重排得分。</p></div>
              <div className="method-badge">{health?.retrieval_mode || "Dense + BM25 + RRF"}</div>
            </div>
            <form className="search-box" onSubmit={(event) => void runSearch(event)}>
              <select value={searchSpaceId} onChange={(event) => setSearchSpaceId(event.target.value)} aria-label="检索知识域">
                <option value="">全部知识域</option>
                {spaces.map((space) => <option key={space.id} value={space.id}>{space.name}</option>)}
              </select>
              <Icon>⌕</Icon><input value={searchQuery} onChange={(event) => setSearchQuery(event.target.value)} placeholder="输入要检索的问题" aria-label="检索问题" />
              <button type="submit" className="primary-button" disabled={searching || !documents.length}>{searching ? "检索中…" : "运行检索"}</button>
            </form>
            {!documents.length ? (
              <div className="empty-library"><div>⌕</div><h3>没有可检索内容</h3><p>先去“文档与切块”上传知识文档。</p></div>
            ) : searchResults.length ? (
              <div className="results-list">
                <div className="results-head"><strong>召回结果</strong><span>{searchPlan ? `${searchPlan.route} 路由 · top_k=${searchPlan.top_k} · 候选=${searchPlan.candidate_limit}` : "按综合相关度排序"}</span></div>
                {searchResults.map((result, index) => (
                  <article key={result.chunk_id} className="result-card">
                    <div className="result-rank">{String(index + 1).padStart(2, "0")}</div>
                    <div className="result-body">
                      <div className="result-source"><strong>{result.document_name}</strong><span>{result.space_name ? `${result.space_name} · ` : ""}{result.document_version ? `${result.document_version} · ` : ""}{locationLabel(result)}{result.heading ? ` · ${result.heading}` : ""}</span></div>
                      <p>{result.content}</p>
                      <div className="result-scores">
                        <span>综合 <b>{safeScore(result.score).toFixed(3)}</b></span>
                        <span>语义 <b>{safeScore(result.semantic_score).toFixed(3)}</b></span>
                        <span>关键词 <b>{safeScore(result.keyword_score).toFixed(3)}</b></span>
                        {typeof result.rerank_score === "number" && <span>重排 <b>{safeScore(result.rerank_score).toFixed(3)}</b></span>}
                        <i><em style={{ width: scoreWidth(result.score) }} /></i>
                      </div>
                    </div>
                  </article>
                ))}
              </div>
            ) : (
              <div className="search-placeholder"><div className="radar"><i /><i /><i /></div><h3>准备检查召回质量</h3><p>点击“运行检索”，查看向量相似度、关键词分数和最终排序。</p></div>
            )}
          </div>
        )}

        {tab === "members" && currentUser.role === "admin" && (
          <div className="page-content members-page">
            <div className="section-head">
              <div><div className="eyebrow">IDENTITY & ACCESS</div><h1>成员与权限</h1><p>通过邀请制账号、企业角色和知识域授权控制数据访问范围。</p></div>
              <span className="method-badge">{members.filter((member) => member.status === "active").length} 位有效成员</span>
            </div>

            <div className="members-grid">
              <section className="member-list-card">
                <div className="overview-title"><div><div className="eyebrow">TEAM MEMBERS</div><h2>企业成员</h2></div><span>{members.length} 人</span></div>
                <div className="member-table">
                  {members.map((member) => (
                    <article key={member.id} className={member.status === "disabled" ? "disabled" : ""}>
                      <span className="account-avatar">{member.display_name.slice(0, 1).toUpperCase()}</span>
                      <div className="member-identity"><strong>{member.display_name}{member.id === currentUser.id ? "（当前账号）" : ""}</strong><span>{member.email || member.id}</span></div>
                      <select value={member.role} onChange={(event) => void updateMemberRole(member, event.target.value as User["role"])} disabled={member.id === currentUser.id} aria-label={`${member.display_name}的角色`}>
                        <option value="viewer">viewer · 只读</option>
                        <option value="editor">editor · 编辑</option>
                        <option value="admin">admin · 管理</option>
                      </select>
                      <button className={member.status === "active" ? "member-disable" : "member-enable"} onClick={() => void toggleMemberStatus(member)} disabled={member.id === currentUser.id}>{member.status === "active" ? "停用" : "启用"}</button>
                    </article>
                  ))}
                  {!members.length && <p className="permission-empty">正在读取企业成员…</p>}
                </div>
              </section>

              <section className="invite-card">
                <div className="eyebrow">INVITE MEMBER</div>
                <h2>邀请新成员</h2>
                <p>生成一次性邀请链接。成员设置密码后自动加入当前企业，并按角色获得基础权限。</p>
                <form onSubmit={createMemberInvitation}>
                  <label>姓名<input value={inviteName} onChange={(event) => setInviteName(event.target.value)} placeholder="例如：张晨" required /></label>
                  <label>邮箱<input type="email" value={inviteEmail} onChange={(event) => setInviteEmail(event.target.value)} placeholder="name@company.com" required /></label>
                  <label>企业角色<select value={inviteRole} onChange={(event) => setInviteRole(event.target.value as User["role"])}><option value="viewer">viewer · 查看授权知识</option><option value="editor">editor · 上传和更新</option><option value="admin">admin · 管理成员与权限</option></select></label>
                  <button className="primary-button" type="submit">生成邀请链接</button>
                </form>
                {createdInviteUrl && <div className="invite-result"><span>邀请链接（72 小时有效）</span><code>{createdInviteUrl}</code><button onClick={() => { void navigator.clipboard.writeText(createdInviteUrl); notify("邀请链接已复制"); }}>复制链接</button></div>}
                <div className="invitation-history">
                  <strong>最近邀请</strong>
                  {invitations.slice(0, 5).map((invitation) => <span key={invitation.id}>{invitation.email}<b>{invitation.accepted_at ? "已加入" : "待接受"}</b></span>)}
                </div>
              </section>
            </div>
          </div>
        )}
      </section>

      {permissionSpace && (
        <div className="drawer-backdrop" onMouseDown={(event) => { if (event.currentTarget === event.target) setPermissionSpace(null); }}>
          <aside className="permission-drawer" aria-label="知识域权限管理">
            <div className="drawer-head">
              <div><div className="eyebrow">SPACE RBAC</div><h2>{permissionSpace.name}</h2><p>从企业成员中选择账号，授予查看、上传或管理权限。</p></div>
              <button onClick={() => setPermissionSpace(null)} aria-label="关闭">×</button>
            </div>
            <form className="permission-form" onSubmit={grantSpacePermission}>
              <label>企业成员<select value={permissionSubject} onChange={(event) => setPermissionSubject(event.target.value)}><option value="">请选择成员</option>{members.map((member) => <option key={member.id} value={member.id}>{member.display_name} · {member.email}</option>)}</select></label>
              <label>权限级别<select value={permissionLevel} onChange={(event) => setPermissionLevel(event.target.value as SpacePermission["permission"])}><option value="viewer">viewer · 查看</option><option value="editor">editor · 上传更新</option><option value="admin">admin · 权限管理</option></select></label>
              <button className="primary-button" type="submit" disabled={!permissionSubject.trim()}>授予权限</button>
            </form>
            <div className="permission-list">
              <div className="overview-title"><h2>当前授权</h2><span>{spacePermissions.length} 条</span></div>
              {spacePermissions.map((permission) => (
                <article key={`${permission.subject_type}-${permission.subject_id}`}>
                  <div><strong>{permission.subject_id}</strong><span>{permission.subject_type} · {permission.permission}</span></div>
                  <button onClick={() => void revokeSpacePermission(permission)}>撤销</button>
                </article>
              ))}
              {!spacePermissions.length && <p className="permission-empty">暂无显式授权。</p>}
            </div>
          </aside>
        </div>
      )}

      {selectedDocument && (
        <div className="drawer-backdrop" onMouseDown={(event) => { if (event.currentTarget === event.target) setSelectedDocument(null); }}>
          <aside className="chunk-drawer" aria-label="切块检查器">
            <div className="drawer-head">
              <div><div className="eyebrow">CHUNK INSPECTOR</div><h2>{selectedDocument.name}</h2><p>{selectedDocument.chunk_count} 个切块 · 目标约 900 字符 · 120 字符重叠</p></div>
              <button onClick={() => setSelectedDocument(null)} aria-label="关闭">×</button>
            </div>
            <div className="chunk-legend"><span><i className="heading-color" />识别标题</span><span><i className="body-color" />正文内容</span><span>字符数用于检查切分是否均衡</span></div>
            <div className="chunk-list">
              {chunksLoading ? <div className="drawer-loading"><i /><span>读取切块…</span></div> : chunks.map((chunk) => (
                <article key={chunk.id} className="chunk-card">
                  <div className="chunk-top"><strong>CHUNK {String(chunk.index + 1).padStart(2, "0")}</strong><span>{chunk.page_start ? `第 ${chunk.page_start} 页 · ` : ""}{chunk.char_count} 字符</span></div>
                  {chunk.heading && <h3>{chunk.heading}</h3>}
                  <p>{chunk.content.replace(chunk.heading ? `${chunk.heading}\n` : "", "")}</p>
                </article>
              ))}
            </div>
          </aside>
        </div>
      )}

      {(passwordOpen || currentUser.must_change_password) && (
        <div className="password-backdrop" onMouseDown={(event) => {
          if (event.currentTarget === event.target && !currentUser.must_change_password) setPasswordOpen(false);
        }}>
          <section className="password-dialog" role="dialog" aria-modal="true" aria-label="修改密码">
            <div className="eyebrow">ACCOUNT SECURITY</div>
            <h2>{currentUser.must_change_password ? "首次登录，请修改密码" : "修改登录密码"}</h2>
            <p>修改成功后会撤销该账号的其他登录会话，仅保留当前设备。</p>
            <form onSubmit={changePassword}>
              <label>当前密码<input type="password" value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} autoComplete="current-password" required /></label>
              <label>新密码<input type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} placeholder="至少 10 位，包含字母和数字" autoComplete="new-password" required /></label>
              <label>确认新密码<input type="password" value={confirmPassword} onChange={(event) => setConfirmPassword(event.target.value)} autoComplete="new-password" required /></label>
              {passwordError && <div className="auth-error">{passwordError}</div>}
              <div className="password-actions">
                {!currentUser.must_change_password && <button type="button" className="ghost-button" onClick={() => setPasswordOpen(false)}>取消</button>}
                <button type="submit" className="primary-button" disabled={passwordSubmitting || newPassword.length < 10}>{passwordSubmitting ? "正在更新…" : "确认修改"}</button>
              </div>
            </form>
          </section>
        </div>
      )}

      {toast && <div className="toast"><span>i</span>{toast}</div>}
    </main>
  );
}
