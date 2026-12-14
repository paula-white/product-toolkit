import { LitElement, html, css } from 'lit'
import { customElement, property, state } from 'lit/decorators.js'

/** A card with a heading and an action. */
@customElement('app-card')
export class AppCard extends LitElement {
  static styles = css`
    :host { display: block; padding: var(--app-card-padding, 24px); border-radius: 8px; }
    h2 { font-size: 1.25rem; margin: 0 0 12px; }
    :host([tone="quiet"]) { background: #F4F4F8; }
  `

  @property() heading = ''
  @property({ type: Boolean, reflect: true }) elevated = false
  @property({ reflect: true }) tone: 'default' | 'quiet' = 'default'
  @state() private open = false

  render() {
    return html`<h2 part="title">${this.heading}</h2><slot></slot><x-button variant="ghost">More</x-button>`
  }
}
