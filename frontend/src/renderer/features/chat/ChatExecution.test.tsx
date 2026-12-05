import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { ChatExecution } from './ChatExecution'

test('groups only consecutive steps and keeps their order after the reply', () => {
  const markup = renderToStaticMarkup(
    <ChatExecution
      execution={{
        duration_ms: 2500,
        steps: [
          { type: 'tool', name: 'get_game_state', arguments: '{}' },
          { type: 'reasoning', text: '检查当前楼层。' },
          { type: 'reasoning', text: '查一下相关道具。' },
          { type: 'tool', name: 'wiki_lookup', arguments: '{"key":"圣心"}' },
          { type: 'tool', name: 'wiki_read', arguments: '{"page_id":"C182"}' },
          { type: 'reasoning', text: '根据结果给出建议。' },
        ],
      }}
    />,
  )

  const groups = markup.match(/<details class="execution-section">.*?<\/details>/gs) ?? []
  expect(markup).toContain('<details class="execution">')
  expect(markup).toContain('耗时 2.5 秒 · 调用工具 3 次')
  expect(groups).toHaveLength(4)
  expect(groups[0]).toContain('get_game_state')
  expect(groups[1]).toContain('检查当前楼层。\n\n查一下相关道具。')
  expect(groups[2]).toContain('wiki_lookup（&quot;圣心&quot;）')
  expect(groups[2]).toContain('wiki_read（&quot;C182&quot;）')
  expect(groups[3]).toContain('根据结果给出建议。')
})
