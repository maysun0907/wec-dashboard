"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/** Mount a heavy, below-the-fold client widget once, just before it scrolls into view. */
export function NearViewport({ children, fallback }: { children: ReactNode; fallback: ReactNode }) {
  const anchor = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    if (!anchor.current) return;
    if (!("IntersectionObserver" in window)) {
      const frame = requestAnimationFrame(() => setVisible(true));
      return () => cancelAnimationFrame(frame);
    }
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry?.isIntersecting) return;
      observer.disconnect();
      setVisible(true);
    }, { rootMargin: "400px 0px" });
    observer.observe(anchor.current);
    return () => observer.disconnect();
  }, []);

  return visible ? children : <div ref={anchor}>{fallback}</div>;
}
