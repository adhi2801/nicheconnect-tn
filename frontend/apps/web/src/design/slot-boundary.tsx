"use client";

import { Component, type ReactNode } from "react";

/** A design that throws shows nothing, instead of taking the whole page down with it (HD-002). Its slot keeps its size, so nothing moves. */
export class SlotBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}
