import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { LanguageContext, resolveLanguage } from './i18n'
import { ChatExecution } from './features/chat/ChatExecution'

test('language follows the system unless explicitly selected', () => {
  expect(resolveLanguage('system', 'zh-TW')).toBe('zh-CN')
  expect(resolveLanguage('system', 'en-GB')).toBe('en')
  expect(resolveLanguage('system', 'fr')).toBe('en')
  expect(resolveLanguage('en', 'zh-CN')).toBe('en')
  expect(resolveLanguage('zh-CN', 'en')).toBe('zh-CN')
})

test('English labels preserve original tool arguments', () => {
  const html = renderToStaticMarkup(
    <LanguageContext.Provider value="en">
      <ChatExecution
        execution={{
          duration_ms: 2500,
          steps: [{ type: 'tool', name: 'wiki_lookup', arguments: '{"key":"圣心"}' }],
        }}
      />
    </LanguageContext.Provider>,
  )
  expect(html).toContain('Tool calls: 1')
  expect(html).toContain('圣心')
  expect(html).not.toContain('调用工具')
})
