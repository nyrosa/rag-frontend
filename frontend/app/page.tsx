"use client";

import { ChangeEvent, DragEvent, FormEvent, KeyboardEvent, useEffect, useRef, useState } from "react";
import { motion, useReducedMotion } from "motion/react";

type Message = { id: string; role: "user" | "assistant"; text: string; time: string };
type Conversation = { id: string; title: string; messages: Message[] };
type DocumentItem = { id: string; name: string; size: number; addedAt: string };

const STORAGE_KEY = "mosaic-rag-preview-conversations-v1";
const MAX_FILE_SIZE = 25 * 1024 * 1024;
const makeConversation = (): Conversation => ({
  id: crypto.randomUUID(),
  title: "New conversation",
  messages: [],
});

function Icon({ name, size = 20 }: { name: string; size?: number }) {
  const common = { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true as const };
  const paths: Record<string, React.ReactNode> = {
    spark: <><path d="m12 3 1.6 5.4L19 10l-5.4 1.6L12 17l-1.6-5.4L5 10l5.4-1.6L12 3Z"/><path d="m19 16 .8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16Z"/></>,
    plus: <><path d="M12 5v14M5 12h14"/></>,
    file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M8 13h8M8 17h6"/></>,
    upload: <><path d="M12 16V4m-4 4 4-4 4 4"/><path d="M4 16v4h16v-4"/></>,
    send: <><path d="m22 2-7 20-4-9-9-4Z"/><path d="M22 2 11 13"/></>,
    message: <><path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8v.5Z"/></>,
    trash: <><path d="M3 6h18M8 6V4h8v2m3 0-1 14H6L5 6m4 4v6m6-6v6"/></>,
    check: <><path d="m5 12 4 4L19 6"/></>,
    book: <><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2Z"/></>,
  };
  return <svg {...common}>{paths[name] ?? paths.spark}</svg>;
}

function formatSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function timeNow() {
  return new Intl.DateTimeFormat("en", { hour: "numeric", minute: "2-digit" }).format(new Date());
}

export default function Home() {
  const reduceMotion = useReducedMotion();
  const animateAmbient = reduceMotion === false;
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeId, setActiveId] = useState("");
  const [documents, setDocuments] = useState<DocumentItem[]>([]);
  const [draft, setDraft] = useState("");
  const [notice, setNotice] = useState("");
  const [sending, setSending] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [ready, setReady] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const messageInput = useRef<HTMLTextAreaElement>(null);
  const endOfMessages = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let stored: Conversation[] = [];
    try {
      const parsed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]") as Conversation[];
      if (Array.isArray(parsed)) stored = parsed;
    } catch {
      localStorage.removeItem(STORAGE_KEY);
    }
    const initial = stored.length ? stored : [makeConversation()];
    // Restore the external browser store after hydration to keep server/client markup aligned.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setConversations(initial);
    setActiveId(initial[0].id);
    setReady(true);
  }, []);

  useEffect(() => {
    if (ready) localStorage.setItem(STORAGE_KEY, JSON.stringify(conversations));
  }, [conversations, ready]);

  useEffect(() => {
    endOfMessages.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [activeId, conversations, sending]);

  const activeConversation = conversations.find((conversation) => conversation.id === activeId) ?? conversations[0];
  const messages = activeConversation?.messages ?? [];

  async function addFiles(files: FileList | File[]) {
    const list = Array.from(files);
    if (!list.length) return;
    const accepted: DocumentItem[] = [];
    const errors: string[] = [];

    for (const file of list) {
      if (!file.size) { errors.push(`${file.name || "File"} is empty.`); continue; }
      if (!file.name.toLowerCase().endsWith(".pdf") && file.type !== "application/pdf") { errors.push(`${file.name} isn’t a PDF.`); continue; }
      if (file.size > MAX_FILE_SIZE) { errors.push(`${file.name} is larger than 25 MB.`); continue; }
      if ((await file.slice(0, 5).text()) !== "%PDF-") { errors.push(`${file.name} doesn’t have a valid PDF header.`); continue; }
      if (documents.some((item) => item.name === file.name && item.size === file.size) || accepted.some((item) => item.name === file.name && item.size === file.size)) { errors.push(`${file.name} is already in your list.`); continue; }
      accepted.push({ id: crypto.randomUUID(), name: file.name, size: file.size, addedAt: timeNow() });
    }

    if (accepted.length) setDocuments((current) => [...current, ...accepted]);
    setNotice([...accepted.map((item) => `${item.name} added to this preview. It hasn’t been uploaded to a server.`), ...errors].join(" "));
  }

  function handleFiles(event: ChangeEvent<HTMLInputElement>) {
    addFiles(event.target.files ?? []);
    event.target.value = "";
  }

  function onDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    addFiles(event.dataTransfer.files);
  }

  function createConversation() {
    const conversation = makeConversation();
    setConversations((current) => [conversation, ...current]);
    setActiveId(conversation.id);
    setDraft("");
    setNotice("");
  }

  function deleteConversation(id: string) {
    const remaining = conversations.filter((conversation) => conversation.id !== id);
    if (!remaining.length) remaining.push(makeConversation());
    setConversations(remaining);
    if (id === activeId) setActiveId(remaining[0].id);
  }

  function sendMessage(event?: FormEvent) {
    event?.preventDefault();
    const text = draft.trim();
    if (!text || sending || !activeConversation) return;
    const userMessage: Message = { id: crypto.randomUUID(), role: "user", text, time: timeNow() };
    const firstTitle = text.length > 34 ? `${text.slice(0, 34).trim()}…` : text;
    setConversations((current) => current.map((conversation) => conversation.id === activeId
      ? { ...conversation, title: conversation.messages.length ? conversation.title : firstTitle, messages: [...conversation.messages, userMessage] }
      : conversation));
    setDraft("");
    if (messageInput.current) messageInput.current.style.height = "auto";
    setSending(true);
    window.setTimeout(() => {
      const response: Message = {
        id: crypto.randomUUID(), role: "assistant",
        text: "This is a local preview, so I can’t search your documents or contact an AI service yet. Your message is saved here in this browser. Connect your backend API to enable document-grounded answers.",
        time: timeNow(),
      };
      setConversations((current) => current.map((conversation) => conversation.id === activeId
        ? { ...conversation, messages: [...conversation.messages, response] }
        : conversation));
      setSending(false);
    }, 550);
  }

  function handleComposerKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage();
    }
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#home" aria-label="Mosaic home"><span className="brand-mark"><Icon name="spark" size={19} /></span><span>Mosaic<span className="brand-light">.ai</span></span></a>
        <nav className="top-nav" aria-label="Main navigation"><a className="nav-active" href="#workspace">Workspace</a><a href="#documents">Documents</a><a href="#chat">How it works</a></nav>
        <a className="top-action" href="#workspace">Open workspace <span aria-hidden="true">↗</span></a>
      </header>

      <section className="hero" id="home">
        <div className="ambient-motion" aria-hidden="true">
          <motion.div className="ambient-shape ambient-peach" animate={animateAmbient ? { x: [0, 14, -7, 0], y: [0, -12, 8, 0], rotate: [0, 18, -9, 0] } : { x: 0, y: 0, rotate: 0 }} transition={{ duration: 16, repeat: Infinity, ease: "easeInOut" }} />
          <motion.div className="ambient-shape ambient-lilac" animate={animateAmbient ? { x: [0, -10, 9, 0], y: [0, 10, -11, 0], rotate: [0, -24, 12, 0] } : { x: 0, y: 0, rotate: 0 }} transition={{ duration: 19, repeat: Infinity, ease: "easeInOut", delay: 1 }} />
          <motion.div className="ambient-shape ambient-teal" animate={animateAmbient ? { x: [0, 12, -8, 0], y: [0, -9, 12, 0], rotate: [0, 16, -12, 0] } : { x: 0, y: 0, rotate: 0 }} transition={{ duration: 14, repeat: Infinity, ease: "easeInOut", delay: 2 }} />
          <motion.div className="ambient-shape ambient-sun" animate={animateAmbient ? { rotate: [0, 25, -10, 0], scale: [1, 1.08, .96, 1] } : { rotate: 0, scale: 1 }} transition={{ duration: 21, repeat: Infinity, ease: "easeInOut" }} />
        </div>
        <div className="hero-copy">
          <div className="eyebrow"><span className="eyebrow-dot" /> YOUR KNOWLEDGE, IN CONVERSATION</div>
          <h1>Good answers start<br />with <span>your knowledge.</span></h1>
          <p>Bring your documents together and ask questions in one calm, focused workspace.</p>
          <a className="primary-button" href="#workspace">Explore your workspace <span aria-hidden="true">→</span></a>
          <div className="hero-note"><span className="note-check"><Icon name="check" size={13} /></span> Your files stay yours. Add a PDF to get started.</div>
        </div>
        <div className="hero-art" aria-label="Illustration of a document knowledge assistant">
          <div className="art-orb orb-peach" /><div className="art-orb orb-lilac" /><div className="art-leaf leaf-one" /><div className="art-leaf leaf-two" />
          <div className="mini-window"><div className="mini-top"><span className="mini-brand-dot" /> <i /><i /><i /></div><div className="mini-body"><div className="mini-side"><b /><b /><b /><b /></div><div className="mini-content"><span className="mini-label">YOUR KNOWLEDGE SPACE</span><strong>Everything in<br />one place.</strong><div className="mini-lines"><i /><i /><i /></div><div className="mini-tags"><b>Research</b><b>Notes</b></div></div></div><div className="mini-chat"><span className="chat-spark"><Icon name="spark" size={14} /></span><span>Ask your documents anything</span><b>↑</b></div></div>
          <div className="floating-file"><span className="file-icon"><Icon name="file" size={17} /></span><span><b>Project brief.pdf</b><small>Ready to explore</small></span><span className="file-check"><Icon name="check" size={13} /></span></div>
          <div className="art-caption"><span className="caption-dot" /> A little more clarity, every day</div>
        </div>
      </section>

      <section className="value-section" aria-labelledby="flow-title">
        <div className="section-heading"><span className="section-kicker">A CLEARER WAY TO THINK</span><h2 id="flow-title">From files to <span className="found-highlight">“found it.”</span></h2><p>A friendly home for the knowledge you already have.</p><span className="heading-doodles" aria-hidden="true"><i /><i /><i /></span></div>
        <div className="value-grid">
          <article className="value-card card-rose"><span className="value-icon rose-icon"><Icon name="book" size={21} /></span><div><h3>Bring it together</h3><p>Keep your PDFs close at hand in one tidy workspace.</p></div><span className="card-number">01</span></article>
          <article className="value-card card-lilac"><span className="value-icon lilac-icon"><Icon name="message" size={21} /></span><div><h3>Ask naturally</h3><p>Put your questions in plain language and follow the thread.</p></div><span className="card-number">02</span></article>
          <article className="value-card card-yellow"><span className="value-icon yellow-icon"><Icon name="spark" size={21} /></span><div><h3>Find your focus</h3><p>Spend less time searching and more time moving forward.</p></div><span className="card-number">03</span></article>
        </div>
      </section>

      <section className="workspace-section" id="workspace">
        <div className="workspace-heading"><div><span className="section-kicker">YOUR PERSONAL KNOWLEDGE SPACE</span><h2>Welcome to your workspace</h2><p>A fresh place for your files, thoughts, and next good question.</p></div><div className="preview-pill"><span /> Local preview</div></div>
        <div className="workspace-grid">
          <div className="left-column">
            <section className="panel upload-panel" id="documents" aria-labelledby="upload-title">
              <div className="panel-heading"><div><span className="panel-icon"><Icon name="file" size={19} /></span><div><h3 id="upload-title">Your documents</h3><p>Start with a PDF, add more whenever you like.</p></div></div><span className="count-pill">{documents.length} {documents.length === 1 ? "file" : "files"}</span></div>
              <div className={`dropzone${dragging ? " is-dragging" : ""}`} onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={onDrop}>
                <input ref={fileInput} className="visually-hidden" type="file" accept="application/pdf,.pdf" multiple onChange={handleFiles} aria-label="Choose PDF files" />
                <button type="button" className="upload-icon-button" onClick={() => fileInput.current?.click()} aria-label="Choose PDF files"><Icon name="upload" size={20} /></button>
                <strong>Drop your files here</strong><span>or <button type="button" className="text-button" onClick={() => fileInput.current?.click()}>browse files</button></span>
                <small>PDF documents · Up to 25 MB each</small>
              </div>
              {notice && <div className="notice" role="status">{notice}</div>}
              <div className="document-list" aria-live="polite">
                {documents.length === 0 ? <div className="empty-documents"><span className="empty-doc-icon"><Icon name="file" size={17} /></span><span><b>No documents yet</b><small>Your files will show up here.</small></span></div> : documents.map((document) => <div className="document-row" key={document.id}><span className="document-type">PDF</span><span className="document-details"><b title={document.name}>{document.name}</b><small>{formatSize(document.size)} · Added {document.addedAt}</small></span><span className="document-status" title="Added to this browser preview"><Icon name="check" size={14} /></span><button type="button" className="icon-button remove-document" aria-label={`Remove ${document.name}`} onClick={() => setDocuments((current) => current.filter((item) => item.id !== document.id))}><Icon name="trash" size={16} /></button></div>)}
              </div>
              <div className="privacy-note"><span className="lock-mark">◇</span> Files stay in this page preview and aren’t sent anywhere.</div>
            </section>

            <section className="panel conversations-panel" aria-labelledby="conversation-title">
              <div className="panel-heading"><div><span className="panel-icon lilac-icon"><Icon name="message" size={18} /></span><div><h3 id="conversation-title">Recent conversations</h3><p>Pick up where you left off.</p></div></div><button type="button" className="new-chat-button" onClick={createConversation}><Icon name="plus" size={16} /><span>New chat</span></button></div>
              <div className="conversation-list">{conversations.map((conversation) => <div className={`conversation-row${conversation.id === activeId ? " selected" : ""}`} key={conversation.id}><button type="button" onClick={() => { setActiveId(conversation.id); setNotice(""); }}><span className="conversation-bubble"><Icon name="message" size={15} /></span><span className="conversation-title">{conversation.title}</span>{conversation.id === activeId && <span className="active-indicator" />}</button><button type="button" className="icon-button delete-chat" aria-label={`Delete ${conversation.title}`} onClick={() => deleteConversation(conversation.id)}><Icon name="trash" size={15} /></button></div>)}</div>
            </section>
          </div>

          <section className="panel chat-panel" id="chat" aria-labelledby="chat-title">
            <div className="chat-header"><div className="assistant-avatar"><Icon name="spark" size={20} /></div><div className="chat-title-wrap"><h3 id="chat-title">Your AI assistant</h3><span><i /> Ready when you are</span></div><button type="button" className="chat-menu" aria-label="Conversation information" title="Conversation information">···</button></div>
            <div className="chat-messages" aria-live="polite">
              {!messages.length ? <div className="chat-welcome"><div className="welcome-glow"><Icon name="spark" size={24} /></div><span className="welcome-kicker">A FRESH START</span><h3>What would you like<br />to figure out?</h3><p>Your questions and ideas can start right here.</p><div className="suggestions-label">A few ideas to get going</div><div className="suggestions"><button type="button" onClick={() => setDraft("What should I know from my documents?")}>What should I know from my documents? <span>↗</span></button><button type="button" onClick={() => setDraft("Can you help me find a key detail?")}>Help me find a key detail <span>↗</span></button></div></div> : <div className="message-thread">{messages.map((message) => <div className={`message-row ${message.role}`} key={message.id}><div className="message-avatar">{message.role === "assistant" ? <Icon name="spark" size={15} /> : "Y"}</div><div className="message-content"><div className="message-meta"><b>{message.role === "assistant" ? "Mosaic assistant" : "You"}</b><time>{message.time}</time></div><p>{message.text}</p></div></div>)}{sending && <div className="message-row assistant"><div className="message-avatar"><Icon name="spark" size={15} /></div><div className="typing-indicator" aria-label="Assistant is preparing a preview reply"><i /><i /><i /></div></div>}<div ref={endOfMessages} /></div>}
            </div>
            <form className="composer" onSubmit={sendMessage}><label className="visually-hidden" htmlFor="message-input">Ask a question</label><textarea id="message-input" ref={messageInput} value={draft} onChange={(event) => { setDraft(event.target.value); event.target.style.height = "auto"; event.target.style.height = `${Math.min(event.target.scrollHeight, 120)}px`; }} onKeyDown={handleComposerKey} rows={1} placeholder="Ask anything about your knowledge…" disabled={sending} /><div className="composer-tools"><span><kbd>↵</kbd> to send <span className="shortcut-divider">·</span> <kbd>shift</kbd> + <kbd>↵</kbd> for a new line</span><button type="submit" className="send-button" disabled={!draft.trim() || sending} aria-label="Send message"><Icon name="send" size={17} /></button></div></form>
            <div className="chat-footnote"><span className="preview-dot" /> Preview mode · Answers are not generated by an AI yet.</div>
          </section>
        </div>
      </section>

      <footer className="footer"><a className="brand footer-brand" href="#home"><span className="brand-mark"><Icon name="spark" size={16} /></span><span>Mosaic<span className="brand-light">.ai</span></span></a><span>Make room for your next good idea.</span><a href="#workspace">Back to workspace ↑</a></footer>
    </main>
  );
}
