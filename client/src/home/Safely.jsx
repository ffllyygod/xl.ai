import { Component } from 'react'

// If one part fails to load or run, show something else there and keep the rest of the page.
export default class Safely extends Component {
  state = { broken: false }
  static getDerivedStateFromError() { return { broken: true } }
  render() { return this.state.broken ? this.props.fallback : this.props.children }
}
