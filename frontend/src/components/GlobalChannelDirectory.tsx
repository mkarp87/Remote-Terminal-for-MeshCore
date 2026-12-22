import { useState } from 'react';
import { api } from '../api';
import type { CrackerPanelProps } from './CrackerPanel';

type Entry = {
  name: string;
  key: string;
  added: boolean;
  packets: number;
  last_heard: number | null;
};
export function GlobalChannelDirectory({
  onChannelCreate,
}: Pick<CrackerPanelProps, 'onChannelCreate'>) {
  const [rows, setRows] = useState<Entry[]>([]);
  const [query, setQuery] = useState('');
  const [heard, setHeard] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState('');
  const [historical, setHistorical] = useState(true);
  const [tryName, setTryName] = useState('');
  const [tried, setTried] = useState<Entry | null>(null);
  async function load(scan: boolean) {
    setBusy(true);
    setError('');
    try {
      const res = await fetch(`./api/channels/global-directory?scan=${scan}`);
      if (!res.ok) throw new Error(await res.text());
      const data = (await res.json()) as { channels: Entry[] };
      setRows(data.channels);
      setHeard(scan);
      setSelected([]);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function testName() {
    const name = tryName.trim();
    if (!name) return;
    setBusy(true);
    setError('');
    setTried(null);
    try {
      const res = await fetch(
        `./api/channels/global-directory/try?name=${encodeURIComponent(name)}`
      );
      if (!res.ok) throw new Error(await res.text());
      setTried((await res.json()) as Entry);
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  async function add(row: Entry) {
    setBusy(true);
    setError('');
    try {
      await onChannelCreate(row.name, row.key);
      setRows((old) => old.map((r) => (r.key === row.key ? { ...r, added: true } : r)));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  const filtered = rows.filter(
    (r) => (!heard || r.packets > 0) && r.name.toLowerCase().includes(query.toLowerCase())
  );
  const eligible = filtered.filter((r) => !r.added);
  const targets = rows.filter((r) => !r.added && selected.includes(r.key));
  async function bulkAdd() {
    if (!targets.length || !window.confirm(`Add ${targets.length} channels?`)) return;
    setBusy(true);
    setError('');
    setNotice('');
    try {
      const result = await api.bulkCreateHashtagChannels(
        targets.map((r) => r.name),
        historical
      );
      const current = new Set((await api.getChannels()).map((c) => c.key.toUpperCase()));
      setRows((old) => old.map((r) => ({ ...r, added: current.has(r.key.toUpperCase()) })));
      setSelected([]);
      setNotice(
        `${result.message}; ${result.existing_count} already existed; ${result.invalid_names.length} invalid.`
      );
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="border border-border rounded p-2 space-y-2">
      <strong>Global Channel Directory (CPU only)</strong>
      <div className="flex flex-wrap gap-2 items-center">
        <button className="border rounded px-2" disabled={busy} onClick={() => void load(false)}>
          Browse catalog
        </button>
        <button className="border rounded px-2" disabled={busy} onClick={() => void load(true)}>
          Scan stored packets
        </button>
        <input
          className="bg-muted border rounded px-2"
          placeholder="Search channels"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <label>
          <input type="checkbox" checked={heard} onChange={(e) => setHeard(e.target.checked)} />{' '}
          Heard only
        </label>
      </div>
      <div className="flex flex-wrap gap-2 items-center">
        <button
          className="border rounded px-2"
          disabled={busy || !eligible.length}
          onClick={() => setSelected(eligible.map((r) => r.key))}
        >
          Select all filtered ({eligible.length})
        </button>
        <button
          className="border rounded px-2"
          disabled={busy || !selected.length}
          onClick={() => setSelected([])}
        >
          Clear selection
        </button>
        <label>
          <input
            type="checkbox"
            checked={historical}
            disabled={busy}
            onChange={(e) => setHistorical(e.target.checked)}
          />{' '}
          Decrypt history
        </label>
        <button
          className="border rounded px-2"
          disabled={busy || !targets.length}
          onClick={() => void bulkAdd()}
        >
          Add selected ({targets.length})
        </button>
      </div>
      <div className="flex flex-wrap gap-2 items-center">
        <input
          className="bg-muted border rounded px-2"
          placeholder="Test a channel name, e.g. #mygroup"
          aria-label="Channel name to test"
          value={tryName}
          onChange={(e) => setTryName(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') void testName();
          }}
        />
        <button
          className="border rounded px-2"
          disabled={busy || !tryName.trim()}
          onClick={() => void testName()}
        >
          Test name
        </button>
        {tried && (
          <span role="status">
            {tried.name}: {tried.packets} matching stored packet{tried.packets === 1 ? '' : 's'}
            {tried.last_heard
              ? `, last heard ${new Date(tried.last_heard * 1000).toLocaleString()}`
              : ''}
            {tried.added ? ' (already added)' : ''}
          </span>
        )}
        {tried && !tried.added && (
          <button
            className="border rounded px-2"
            disabled={busy}
            onClick={() =>
              void onChannelCreate(tried.name, tried.key).then(() =>
                setTried({ ...tried, added: true })
              )
            }
          >
            Add {tried.name}
          </button>
        )}
      </div>
      {notice && <p role="status">{notice}</p>}
      {busy && <p>Working…</p>}
      {error && <p role="alert">{error}</p>}
      <p className="text-xs">
        {filtered.length} of {rows.length} channels; showing first 100. Matches are from previously
        undecrypted local packets, not global live traffic.
      </p>
      <div className="max-h-48 overflow-auto">
        {filtered.slice(0, 100).map((row) => (
          <div key={row.key} className="flex gap-2 items-center py-1">
            <input
              type="checkbox"
              aria-label={`Select ${row.name}`}
              disabled={busy || row.added}
              checked={!row.added && selected.includes(row.key)}
              onChange={(e) =>
                setSelected((old) =>
                  e.target.checked ? [...old, row.key] : old.filter((k) => k !== row.key)
                )
              }
            />
            <span className="flex-1">{row.name}</span>
            <span>{row.packets} matches</span>
            <button
              className="border rounded px-2"
              disabled={busy || row.added}
              onClick={() => void add(row)}
            >
              {row.added ? 'Added' : 'Add'}
            </button>
          </div>
        ))}
      </div>
    </section>
  );
}
