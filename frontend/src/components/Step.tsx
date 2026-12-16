import type { ReactNode } from 'react'
import { Icon, type IconName } from './Icon'

interface Props {
  icon: IconName
  title: string
  value: string
  open?: boolean
  children: ReactNode
}

export function Step({ icon, title, value, open = false, children }: Props) {
  return (
    <details className="step" open={open}>
      <summary className="step__summary">
        <Icon name={icon} />
        <span className="step__text">
          <span className="step__title">{title}</span>
          <span className="step__value">{value}</span>
        </span>
        <Icon name="down" />
      </summary>
      <div className="step__body">{children}</div>
    </details>
  )
}
