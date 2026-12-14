import styled from 'styled-components'

const Wrap = styled.div`
  border-radius: 6px;
  margin: 1.5rem;
`

export function Card({ children }) {
  return <Wrap style={{ padding: 20, color: '#3d5afe', fontSize: 13 }}>{children}</Wrap>
}

export function glow(el, x) {
  el.style.setProperty('--glow-x', `${x}px`)
}
