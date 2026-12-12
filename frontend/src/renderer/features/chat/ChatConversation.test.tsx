import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { ReplyMarkdown, ReplySources } from './ChatConversation'

test('links Wiki and web sources in and below the reply', () => {
  const wiki = 'https://bindingofisaacrebirth.wiki.gg/wiki/Sacred_Heart#Effects'
  const web = 'https://example.org/mechanics#details'
  const markup = renderToStaticMarkup(
    <>
      <ReplyMarkdown
        text={[
          '[圣心](/wiki/Sacred_Heart#Effects)',
          `[外链](${web})`,
          '[跨站相对链接](//example.org/wiki/Sacred_Heart)',
          '[上层路径](/wiki/../secret)',
        ].join(' ')}
      />
      <ReplySources
        sources={[
          { title: 'Sacred Heart', url: '/wiki/Sacred_Heart#Effects' },
          { title: 'Web source', url: web },
        ]}
      />
    </>,
  )

  expect(markup).toContain('aria-label="引用来源"')
  const links = Array.from(markup.matchAll(/href="([^"]+)" target="_blank"/g), match => match[1])
  expect(links).toEqual([wiki, web, wiki, web])
})

test('keeps footnotes and their return links inside each reply', () => {
  const text = '说明[^1]。\n\n[^1]: 参考资料。'
  const markup = renderToStaticMarkup(
    <>
      <ReplyMarkdown text={text} />
      <ReplyMarkdown text={text} />
    </>,
  )
  const targets = Array.from(markup.matchAll(/href="#([^"]+)"/g), match => match[1])
  expect(targets).toHaveLength(4)
  expect(new Set(targets).size).toBe(4)
  for (const target of targets) expect(markup).toContain('id="' + target + '"')
  expect(markup).not.toContain('target="_blank"')
})
