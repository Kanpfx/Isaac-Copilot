import { useTranslation } from '../../i18n'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { Mic } from 'lucide-react'
import type { VoiceKeyEvent } from '../../../shared/backend'

const sampleRate = 16_000
const maxSeconds = 30

async function encodeWav(recording: Blob) {
  const decoder = new OfflineAudioContext(1, 1, sampleRate)
  const decoded = await decoder.decodeAudioData(await recording.arrayBuffer())
  const samples = decoded.getChannelData(0).subarray(0, sampleRate * maxSeconds)
  const bytes = samples.length * 2
  const wav = new DataView(new ArrayBuffer(44 + bytes))
  wav.setUint32(0, 0x52494646) // RIFF
  wav.setUint32(4, 36 + bytes, true)
  wav.setUint32(8, 0x57415645) // WAVE
  wav.setUint32(12, 0x666d7420) // fmt
  wav.setUint32(16, 16, true)
  wav.setUint16(20, 1, true)
  wav.setUint16(22, 1, true)
  wav.setUint32(24, sampleRate, true)
  wav.setUint32(28, sampleRate * 2, true)
  wav.setUint16(32, 2, true)
  wav.setUint16(34, 16, true)
  wav.setUint32(36, 0x64617461) // data
  wav.setUint32(40, bytes, true)
  samples.forEach((value, index) => {
    const sample = Math.max(-1, Math.min(1, value))
    wav.setInt16(44 + index * 2, Math.round(sample * (sample < 0 ? 32768 : 32767)), true)
  })
  return wav.buffer
}

type InputSource = 'button' | 'shortcut'
interface VoiceAttempt {
  source: InputSource
  recorder?: MediaRecorder
  started?: number
  limit?: ReturnType<typeof setTimeout>
  finishing?: boolean
  uploading?: boolean
}

function stopRecording(attempt: VoiceAttempt) {
  clearTimeout(attempt.limit)
  if (attempt.recorder?.state === 'recording') attempt.recorder.stop()
  attempt.recorder?.stream.getTracks().forEach(track => track.stop())
}

export function VoiceInput({
  available,
  blocked,
  binding,
  onTranscript,
}: {
  available: boolean
  blocked: boolean
  binding: string
  onTranscript: (text: string) => void
}) {
  const t = useTranslation()
  const active = useRef<VoiceAttempt | null>(null)
  const [stage, setStage] = useState<'idle' | 'opening' | 'recording' | 'transcribing'>('idle')
  const [error, setError] = useState('')
  const [transcript, setTranscript] = useState('')
  const receiveTranscript = useEffectEvent(onTranscript)

  function cancel() {
    const attempt = active.current
    active.current = null
    if (attempt) {
      stopRecording(attempt)
      if (attempt.uploading) window.desktop.cancelVoice()
    }
    setStage('idle')
  }

  function finish(source: InputSource) {
    const attempt = active.current
    if (attempt?.source !== source || attempt.finishing) return
    if (attempt.started === undefined || performance.now() - attempt.started < 280) {
      cancel()
      return
    }
    attempt.finishing = true
    setStage('transcribing')
    stopRecording(attempt)
  }

  async function start(source: InputSource) {
    if (!available || blocked || active.current) return
    const attempt: VoiceAttempt = { source }
    active.current = attempt
    setError('')
    setStage('opening')
    let stream: MediaStream | undefined
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } })
      if (active.current !== attempt) {
        stream.getTracks().forEach(track => track.stop())
        return
      }
      const recorder = new MediaRecorder(stream, { mimeType: 'audio/webm;codecs=opus' })
      attempt.recorder = recorder
      const chunks: Blob[] = []
      recorder.ondataavailable = event => {
        if (event.data.size) chunks.push(event.data)
      }
      recorder.onerror = () => {
        if (active.current !== attempt) return
        cancel()
        setError('录音失败，请重试。')
      }
      recorder.onstop = async () => {
        if (active.current !== attempt) return
        if (!attempt.finishing) {
          cancel()
          setError('录音中断，请检查麦克风。')
          return
        }
        try {
          const wav = await encodeWav(new Blob(chunks, { type: recorder.mimeType }))
          if (active.current !== attempt) return
          attempt.uploading = true
          const result = await window.desktop.transcribeVoice(wav)
          if (active.current !== attempt) return
          if ('error' in result) setError(result.error)
          else setTranscript(result.text)
        } catch {
          if (active.current === attempt) setError('无法转写这段录音，请重试。')
        } finally {
          if (active.current === attempt) {
            active.current = null
            setStage('idle')
          }
        }
      }
      recorder.start()
      attempt.started = performance.now()
      attempt.limit = setTimeout(() => finish(source), maxSeconds * 1000)
      setStage('recording')
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      if (active.current !== attempt) return
      cancel()
      setError('无法使用麦克风，请检查设备和 Windows 麦克风权限。')
    }
  }

  const handleShortcut = useEffectEvent((event: VoiceKeyEvent) => {
    if (event === 'down') {
      const focused = document.activeElement
      if (
        document.hasFocus() &&
        focused?.closest('input, textarea, select, [contenteditable="true"]')
      )
        return
      void start('shortcut')
    } else if (event === 'up') finish('shortcut')
    else if (active.current?.source === 'shortcut') cancel()
  })
  const cancelActive = useEffectEvent(cancel)
  useEffect(() => {
    const unsubscribe = window.desktop.onVoiceKey(event => handleShortcut(event))
    return () => {
      unsubscribe()
      cancelActive()
    }
  }, [])
  useEffect(() => {
    if (blocked || !available) cancelActive()
  }, [available, blocked])
  useEffect(() => {
    if (transcript) {
      if (!blocked && available) receiveTranscript(transcript)
      setTranscript('')
    }
  }, [transcript, blocked, available])

  const title = available
    ? `${t('按住说话 · ')}${binding}`
    : t('语音输入需要配置 DeepSeek 官方 API')
  const label = {
    idle: t('语音'),
    opening: t('打开麦克风…'),
    recording: t('录音中'),
    transcribing: t('转写中'),
  }[stage]
  return (
    <>
      <button
        type="button"
        className="toolbar-button voice-button"
        title={title}
        aria-label={title}
        data-recording={stage === 'recording'}
        disabled={!available || blocked || stage === 'transcribing'}
        onPointerDown={event => {
          if (event.button !== 0) return
          event.currentTarget.setPointerCapture(event.pointerId)
          void start('button')
        }}
        onPointerUp={() => finish('button')}
        onLostPointerCapture={() => {
          const attempt = active.current
          if (attempt?.source === 'button' && !attempt.finishing) cancel()
        }}
        onKeyDown={event => {
          if (event.key !== ' ' && event.key !== 'Enter') return
          event.preventDefault()
          if (!event.repeat) void start('button')
        }}
        onKeyUp={event => {
          if (event.key === ' ' || event.key === 'Enter') finish('button')
        }}
      >
        <Mic size={16} />
        <span aria-live="polite">{label}</span>
      </button>
      {error && (
        <span className="voice-error" role="alert">
          {t(error)}
        </span>
      )}
    </>
  )
}
