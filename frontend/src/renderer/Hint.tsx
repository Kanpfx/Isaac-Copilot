import type { ComponentProps, ReactElement } from 'react'
import { Tooltip } from 'radix-ui'

type HintPosition = Pick<ComponentProps<typeof Tooltip.Content>, 'side' | 'align'>

export function Hint({
  children,
  text,
  side,
  align,
  className = 'tooltip',
}: HintPosition & {
  children: ReactElement
  text: string
  className?: string
}) {
  return (
    <Tooltip.Root>
      <Tooltip.Trigger asChild>{children}</Tooltip.Trigger>
      <Tooltip.Portal>
        <Tooltip.Content className={className} side={side} align={align} sideOffset={6}>
          {text}
        </Tooltip.Content>
      </Tooltip.Portal>
    </Tooltip.Root>
  )
}
