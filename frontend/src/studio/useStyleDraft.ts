import { useCallback, useEffect, useRef, useState } from 'react';
import { StyleSpec } from './types';

const MAX_HISTORY = 40;
const DRAFT_KEY_PREFIX = 'studio_draft_v2_';

export function useStyleDraft(initialSpec: StyleSpec | null) {
  const [spec, setSpec] = useState<StyleSpec | null>(initialSpec);
  const [past, setPast] = useState<StyleSpec[]>([]);
  const [future, setFuture] = useState<StyleSpec[]>([]);
  const [dirty, setDirty] = useState(false);
  const lastSavedJsonRef = useRef<string>(initialSpec ? JSON.stringify(initialSpec) : '');

  const loadSpec = useCallback((next: StyleSpec | null) => {
    setSpec(next);
    setPast([]);
    setFuture([]);
    setDirty(false);
    lastSavedJsonRef.current = next ? JSON.stringify(next) : '';
  }, []);

  const updateSpec = useCallback((updater: (prev: StyleSpec) => StyleSpec, recordHistory = true) => {
    setSpec((prev) => {
      if (!prev) return prev;
      const next = updater(prev);
      const nextJson = JSON.stringify(next);
      if (nextJson === JSON.stringify(prev)) return prev;
      if (recordHistory) {
        setPast((h) => [...h.slice(-(MAX_HISTORY - 1)), prev]);
        setFuture([]);
      }
      const isNowDirty = nextJson !== lastSavedJsonRef.current;
      setDirty(isNowDirty);
      try {
        if (isNowDirty) {
          localStorage.setItem(`${DRAFT_KEY_PREFIX}${next.id}`, nextJson);
        } else {
          localStorage.removeItem(`${DRAFT_KEY_PREFIX}${next.id}`);
        }
      } catch {
        /* ignore storage quota */
      }
      return next;
    });
  }, []);

  const undo = useCallback(() => {
    setPast((p) => {
      if (!p.length || !spec) return p;
      const prev = p[p.length - 1];
      setFuture((f) => [spec, ...f.slice(0, MAX_HISTORY - 1)]);
      setSpec(prev);
      setDirty(JSON.stringify(prev) !== lastSavedJsonRef.current);
      return p.slice(0, -1);
    });
  }, [spec]);

  const redo = useCallback(() => {
    setFuture((f) => {
      if (!f.length || !spec) return f;
      const next = f[0];
      setPast((p) => [...p.slice(-(MAX_HISTORY - 1)), spec]);
      setSpec(next);
      setDirty(JSON.stringify(next) !== lastSavedJsonRef.current);
      return f.slice(1);
    });
  }, [spec]);

  const markSaved = useCallback((savedSpec: StyleSpec) => {
    lastSavedJsonRef.current = JSON.stringify(savedSpec);
    setDirty(false);
    try {
      localStorage.removeItem(`${DRAFT_KEY_PREFIX}${savedSpec.id}`);
    } catch {
      /* ignore */
    }
  }, []);

  const checkRecoverableDraft = useCallback((styleId: string): StyleSpec | null => {
    try {
      const raw = localStorage.getItem(`${DRAFT_KEY_PREFIX}${styleId}`);
      if (!raw) return null;
      return JSON.parse(raw) as StyleSpec;
    } catch {
      return null;
    }
  }, []);

  const discardRecoveredDraft = useCallback((styleId: string) => {
    try {
      localStorage.removeItem(`${DRAFT_KEY_PREFIX}${styleId}`);
    } catch {
      /* ignore */
    }
  }, []);

  // Keyboard Undo / Redo
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !e.shiftKey) {
        e.preventDefault();
        undo();
      } else if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z'))) {
        e.preventDefault();
        redo();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [undo, redo]);

  return {
    spec,
    dirty,
    canUndo: past.length > 0,
    canRedo: future.length > 0,
    loadSpec,
    updateSpec,
    undo,
    redo,
    markSaved,
    checkRecoverableDraft,
    discardRecoveredDraft,
  };
}
