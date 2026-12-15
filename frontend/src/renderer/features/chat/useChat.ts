import type { Translate, Language } from '../../i18n'
import { useEffect, useRef, useState } from 'react'
import {
  CHAT_MESSAGE_LIMIT,
  type ChatEvent,
  type ChatMessage,
  type ReasoningMode,
  type ReplyStep,
  type ThreadSummary,
  type ThreadUpdate,
} from '../../../shared/chat'

const emptyMessages: ChatMessage[] = []

interface ActiveRun {
  id: string
  threadId: string
  text: string
  phase: 'waiting' | 'thinking' | 'tool' | 'reply'
  steps: (ReplyStep & { id: string })[]
}

function applyChatEvent(run: ActiveRun, event: ChatEvent): ActiveRun {
  switch (event.type) {
    case 'text':
      return { ...run, phase: 'reply', text: run.text + event.delta }
    case 'text-reset':
      return { ...run, phase: 'tool', text: '' }
    case 'reasoning': {
      if (!event.delta) return run
      const latest = run.steps.at(-1)
      const steps =
        latest?.type === 'reasoning' && latest.id === event.messageId
          ? [...run.steps.slice(0, -1), { ...latest, text: latest.text + event.delta }]
          : [...run.steps, { type: 'reasoning' as const, id: event.messageId, text: event.delta }]
      return { ...run, phase: 'thinking', steps }
    }
    case 'tool':
      return {
        ...run,
        phase: 'tool',
        steps: [...run.steps, { type: 'tool', id: event.callId, name: event.name }],
      }
    case 'tool-args':
      return {
        ...run,
        steps: run.steps.map(step =>
          step.type === 'tool' && step.id === event.callId
            ? { ...step, arguments: (step.arguments ?? '') + event.delta }
            : step,
        ),
      }
  }
}

export function threadTitle(thread: ThreadSummary, t: Translate) {
  return thread.title || thread.preview?.replace(/\s+/g, ' ') || t('新对话')
}

export function useChat(
  backendReady: boolean,
  language: Language,
  reasoning?: ReasoningMode,
  webSearch?: boolean,
) {
  const [threads, setThreads] = useState<ThreadSummary[]>([])
  const [selected, setSelected] = useState<string | null>(null)
  const [detail, setDetail] = useState<{ id: string; messages: ChatMessage[] } | null>(null)
  const [detailFailed, setDetailFailed] = useState(false)
  const [history, setHistory] = useState<'loading' | 'ready' | 'unavailable'>('loading')
  const [storageIssue, setStorageIssue] = useState('')
  const [run, setRun] = useState<ActiveRun | null>(null)
  const [stopping, setStopping] = useState(false)
  const [updatingThread, setUpdatingThread] = useState(false)
  const updating = useRef(false)
  const submitPending = useRef(false)

  const thread = threads.find(entry => entry.id === selected)
  const detailReady = !selected || detail?.id === selected
  const messages = detail?.id === selected ? detail.messages : emptyMessages
  const canManage = backendReady && history === 'ready' && !run && !updatingThread
  const sendEnabled = canManage && detailReady

  useEffect(() => {
    if (!backendReady) return
    let mounted = true
    setHistory('loading')
    setDetail(null)
    setDetailFailed(false)
    setStorageIssue('')
    void window.desktop
      .loadThreads()
      .then(saved => {
        if (!mounted) return
        setThreads(saved)
        setSelected(current =>
          saved.some(entry => entry.id === current && !entry.archived) ? current : null,
        )
        setHistory('ready')
      })
      .catch(() => {
        if (!mounted) return
        setHistory('unavailable')
        setStorageIssue('无法读取本地会话。')
      })

    return () => {
      mounted = false
    }
  }, [backendReady])

  useEffect(() => {
    if (!backendReady || history !== 'ready' || !selected || detailReady || detailFailed) return
    let current = true
    void window.desktop
      .loadThread(selected)
      .then(saved => {
        if (current) setDetail({ id: selected, messages: saved.messages })
      })
      .catch(() => {
        if (!current) return
        setDetailFailed(true)
        setStorageIssue('无法读取该会话，请重试。')
      })
    return () => {
      current = false
    }
  }, [backendReady, history, selected, detailReady, detailFailed])

  async function sendMessage(input: string) {
    const text = input.trim()
    if (
      !sendEnabled ||
      submitPending.current ||
      updating.current ||
      !text ||
      text.length > CHAT_MESSAGE_LIMIT
    )
      return
    submitPending.current = true

    const id = crypto.randomUUID()
    const threadId = thread?.id ?? crypto.randomUUID()
    const updated = [...messages, { id, role: 'user' as const, text }]
    const startedAt = performance.now()
    let currentRun: ActiveRun = { id, threadId, text: '', steps: [], phase: 'waiting' }
    let acceptingEvents = true
    setSelected(threadId)
    setRun(currentRun)
    setStorageIssue('')
    const currentThread = {
      ...thread,
      id: threadId,
      updated_at: Date.now(),
      preview: thread?.preview ?? text,
    }
    setDetail({ id: threadId, messages: updated })
    setThreads(previous => [currentThread, ...previous.filter(entry => entry.id !== threadId)])

    try {
      const saved = await window.desktop.sendChatMessage(
        threadId,
        id,
        text,
        event => {
          if (!acceptingEvents) return
          currentRun = applyChatEvent(currentRun, event)
          setRun(currentRun)
        },
        reasoning,
        webSearch,
        language,
      )
      setThreads(previous => [saved.thread, ...previous.filter(entry => entry.id !== threadId)])
      setDetail({ id: threadId, messages: [...updated, saved.reply] })
    } catch {
      const response: ChatMessage = {
        id: id + '-reply',
        role: 'assistant',
        text: currentRun.text,
        status: 'failed',
        execution: currentRun.steps.length
          ? { duration_ms: Math.round(performance.now() - startedAt), steps: currentRun.steps }
          : undefined,
      }
      setDetail({ id: threadId, messages: [...updated, response] })
    } finally {
      acceptingEvents = false
      submitPending.current = false
      setRun(null)
      setStopping(false)
    }
  }

  function stopMessage() {
    if (!run) return
    setStopping(true)
    window.desktop.stopChatMessage(run.id)
  }

  function selectThread(id: string | null) {
    setStorageIssue('')
    setDetailFailed(false)
    if (id !== selected) setDetail(null)
    setSelected(id)
  }

  async function saveThread(write: () => Promise<void>, error: string, removedId?: string) {
    if (!canManage || updating.current || submitPending.current) return false
    updating.current = true
    setUpdatingThread(true)
    setStorageIssue('')
    try {
      await write()
      if (removedId) {
        setSelected(current => (current === removedId ? null : current))
        setDetail(current => (current?.id === removedId ? null : current))
      }
      return true
    } catch {
      setStorageIssue(error)
      return false
    } finally {
      updating.current = false
      setUpdatingThread(false)
    }
  }

  function updateThread(id: string, changes: ThreadUpdate) {
    return saveThread(
      async () => {
        const saved = await window.desktop.updateThread(id, changes)
        setThreads(previous => previous.map(entry => (entry.id === id ? saved : entry)))
      },
      '无法更新会话，请重试。',
      changes.archived ? id : undefined,
    )
  }

  function deleteThread(id: string) {
    return saveThread(
      async () => {
        await window.desktop.deleteThread(id)
        setThreads(previous => previous.filter(entry => entry.id !== id))
      },
      '无法删除对话，请重试。',
      id,
    )
  }

  return {
    threads,
    selected,
    thread,
    messages,
    history,
    storageIssue,
    run,
    stopping,
    sendEnabled,
    canManage,
    detailReady,
    detailFailed,
    selectThread,
    sendMessage,
    stopMessage,
    updateThread,
    deleteThread,
    updatingThread,
  }
}

export type ChatSession = ReturnType<typeof useChat>
