/**
 * A button that takes its colours from the theme.
 * @slot - The label.
 * @slot icon - An optional leading icon.
 * @csspart control - The inner button.
 * @cssprop --x-button-bg - Fill colour.
 */
class XButton extends HTMLElement {
  static get observedAttributes() { return ['variant', 'disabled', 'size']; }

  constructor() {
    super();
    this.attachShadow({ mode: 'open' }).innerHTML = `
      <style>
        :host { display: inline-block; }
        button {
          padding: 0.75rem 1rem;
          border-radius: var(--radius-md);
          background: var(--x-button-bg, var(--brand));
          color: var(--x-button-fg, #fff);
          font-size: 1rem;
        }
        :host([variant="ghost"]) button { background: transparent; color: var(--brand); }
        :host([variant="danger"]) button { background: #D32F2F; }
        :host(:hover) button { background: #3049D8; }
        :host([disabled]) button { color: #9E9EAD; }
      </style>
      <button part="control"><slot name="icon"></slot><slot></slot></button>`;
  }
}

customElements.define('x-button', XButton);
