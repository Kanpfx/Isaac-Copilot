import { renderToStaticMarkup } from 'react-dom/server'
import { expect, test } from 'vitest'
import { ReplyMarkdown } from './ChatConversation'

test('opens Wiki links and absolute web links at the correct URLs', () => {
  const markup = renderToStaticMarkup(
    <ReplyMarkdown
      fromWiki
      text={[
        '[圣心](C182)',
        '[效果](/wiki/C182#%E6%95%88%E6%9E%9C)',
        '[外链](https://example.org/mechanics#details)',
        '[跨站相对链接](//example.org/wiki/C182)',
      ].join(' ')}
    />,
  )

  expect(markup).toContain('href="https://isaac.huijiwiki.com/wiki/C182" target="_blank"')
  expect(markup).toContain(
    'href="https://isaac.huijiwiki.com/wiki/C182#%E6%95%88%E6%9E%9C" target="_blank"',
  )
  expect(markup).toContain('href="https://example.org/mechanics#details" target="_blank"')
  expect(markup).not.toContain('href="//example.org/wiki/C182"')
  expect(markup).not.toContain('href="https://example.org/wiki/C182"')
})

test('requires an explicit Wiki path when the reply has no Wiki context', () => {
  const markup = renderToStaticMarkup(
    <ReplyMarkdown
      fromWiki={false}
      text="[裸路径](C182) [Wiki 路径](/wiki/C182) [无效地址](/wiki/../C182)"
    />,
  )

  expect(markup).toContain('裸路径 <a href="https://isaac.huijiwiki.com/wiki/C182"')
  expect(markup.match(/<a /g)).toHaveLength(1)
})

test('keeps footnotes and their return links inside each reply', () => {
  const text = '说明[^1]。\n\n[^1]: 参考资料。'
  const markup = renderToStaticMarkup(
    <>
      <ReplyMarkdown fromWiki={false} text={text} />
      <ReplyMarkdown fromWiki text={text} />
    </>,
  )
  const targets = Array.from(markup.matchAll(/href="#([^"]+)"/g), match => match[1])

  expect(targets).toHaveLength(4)
  expect(new Set(targets).size).toBe(4)
  for (const target of targets) expect(markup).toContain(`id="${target}"`)
  expect(markup).not.toContain('target="_blank"')
})
