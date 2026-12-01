import React, { useMemo, useState } from 'react';
import { Copy, FileUp, Plus, Search, Star, Trash2 } from 'lucide-react';
import { Badge, Button, Card, Input } from '../components/ui';
import { StyleSummary } from './types';

interface StyleListProps {
  styles: StyleSummary[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onDuplicate: (id: string) => void;
  onDelete: (id: string) => void;
  onToggleFavorite: (style: StyleSummary) => void;
  onOpenImport: () => void;
  onCreateNew: () => void;
}

export const StyleList: React.FC<StyleListProps> = ({
  styles,
  selectedId,
  onSelect,
  onDuplicate,
  onDelete,
  onToggleFavorite,
  onOpenImport,
  onCreateNew,
}) => {
  const [query, setQuery] = useState('');
  const [nicheFilter, setNicheFilter] = useState<string>('all');

  const niches = useMemo(() => {
    const set = new Set<string>(['all']);
    styles.forEach((s) => {
      if (s.niche) set.add(s.niche);
    });
    return Array.from(set);
  }, [styles]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return styles.filter((s) => {
      if (nicheFilter === 'favorites' && !s.favorite) return false;
      if (nicheFilter !== 'all' && nicheFilter !== 'favorites' && s.niche !== nicheFilter) return false;
      if (q && !s.name.toLowerCase().includes(q) && !s.id.toLowerCase().includes(q) && !s.description.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
  }, [styles, query, nicheFilter]);

  return (
    <Card className="p-2.5 flex flex-col gap-2 h-[380px] lg:h-full lg:min-h-0">
      <div className="flex items-center justify-between gap-2">
        <div className="text-xs font-semibold uppercase tracking-wider text-neutral-500">
          Templates ({styles.length})
        </div>
        <div className="flex items-center gap-1">
          <Button size="sm" variant="secondary" onClick={onOpenImport} title="Import Style JSON or ZIP">
            <FileUp className="w-3.5 h-3.5" /> Import
          </Button>
          <Button size="sm" onClick={onCreateNew} title="New Custom Style">
            <Plus className="w-3.5 h-3.5" />
          </Button>
        </div>
      </div>

      <div className="relative">
        <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-2.5 top-2.5" />
        <Input
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search styles..."
          className="pl-8 h-8 text-xs"
        />
      </div>

      <div className="flex flex-wrap gap-1">
        {niches.slice(0, 6).map((n) => (
          <button
            key={n}
            onClick={() => setNicheFilter(n)}
            className={`px-2 py-0.5 rounded-full text-[10px] font-medium capitalize hairline-border cursor-pointer ${
              nicheFilter === n ? 'bg-black text-white dark:bg-white dark:text-black' : 'text-neutral-500 hover:text-current'
            }`}
          >
            {n}
          </button>
        ))}
        <button
          onClick={() => setNicheFilter(nicheFilter === 'favorites' ? 'all' : 'favorites')}
          className={`px-2 py-0.5 rounded-full text-[10px] font-medium hairline-border cursor-pointer inline-flex items-center gap-1 ${
            nicheFilter === 'favorites' ? 'bg-amber-500 text-black' : 'text-neutral-500'
          }`}
        >
          <Star className="w-2.5 h-2.5 fill-current" /> Fav
        </button>
      </div>

      <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
        {filtered.map((s) => {
          const active = s.id === selectedId;
          return (
            <div
              key={s.id}
              onClick={() => onSelect(s.id)}
              className={`group p-2 rounded-control hairline-border flex items-center gap-2.5 cursor-pointer transition-standard ${
                active
                  ? 'bg-indigo-600/10 border-indigo-500/50 dark:bg-indigo-500/15'
                  : 'hover:bg-black/[0.03] dark:hover:bg-white/[0.04]'
              }`}
            >
              <img
                loading="lazy"
                src={s.poster_url || `/api/styles/${s.id}/poster.jpg`}
                alt={s.name}
                className="w-9 h-14 object-cover rounded-sm bg-neutral-900 shrink-0"
              />
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-1">
                  <span className="text-xs font-semibold truncate">{s.name}</span>
                  {s.is_default && <Badge className="text-[9px] px-1.5 py-0">Default</Badge>}
                </div>
                <div className="text-[10px] text-neutral-500 truncate">
                  {s.cut_mode} • {s.is_custom ? 'Custom' : s.has_override ? 'Edited' : 'Built-in'}
                </div>
              </div>
              <div className="flex flex-col gap-1 opacity-70 group-hover:opacity-100">
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onToggleFavorite(s);
                  }}
                  className={`p-1 rounded hover:bg-black/10 cursor-pointer ${s.favorite ? 'text-amber-500' : 'text-neutral-400'}`}
                  title="Favorite"
                >
                  <Star className={`w-3 h-3 ${s.favorite ? 'fill-current' : ''}`} />
                </button>
                <button
                  onClick={(e) => {
                    e.stopPropagation();
                    onDuplicate(s.id);
                  }}
                  className="p-1 rounded hover:bg-black/10 text-neutral-400 hover:text-current cursor-pointer"
                  title="Duplicate"
                >
                  <Copy className="w-3 h-3" />
                </button>
                {s.is_custom && (
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      onDelete(s.id);
                    }}
                    className="p-1 rounded hover:bg-red-500/15 text-neutral-400 hover:text-red-500 cursor-pointer"
                    title="Delete custom style"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
};
