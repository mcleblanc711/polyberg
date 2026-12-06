import { EventEmitter } from 'events'
import { beforeEach, describe, expect, it, vi } from 'vitest'
const mocks = vi.hoisted(() => ({spawn: vi.fn(), watch: vi.fn(), open: vi.fn()}))
vi.mock('child_process', () => ({spawn: mocks.spawn}))
vi.mock('electron', () => ({dialog: {showOpenDialog: mocks.open}, BrowserWindow: {fromWebContents: () => null}}))
vi.mock('chokidar', () => ({default: {watch: mocks.watch}}))
vi.mock('./repo', () => ({REPO_ROOT: '/synthetic-repo'}))
import { mkdtempSync, writeFileSync } from 'fs'
import { tmpdir } from 'os'
import { join } from 'path'
import { importObservations, readObservationFile, runResearch, researchWatchPaths, startResearchWatch, stopResearchWatch } from './research'
import type { WebContents } from 'electron'

describe('research subprocess and watcher isolation', () => {
  beforeEach(() => { vi.clearAllMocks() })
  it('passes a JSON request over stdin and a fixed public CLI namespace', async () => {
    const child = Object.assign(new EventEmitter(), {
      stdout: new EventEmitter(), stderr: {resume: vi.fn()},
      stdin: Object.assign(new EventEmitter(), {end: vi.fn()}), kill: vi.fn()
    })
    mocks.spawn.mockReturnValue(child)
    process.env.POLYMARKET_PROXY_WALLET = 'SYNTHETIC_SECRET'
    process.env.CLOB_API_KEY = 'SYNTHETIC_SECRET'
    const request = {operation: 'follow', reference: 'market:900001'} as const
    const result = runResearch(request)
    const [, args, options] = mocks.spawn.mock.calls[0]
    expect(args).toEqual(['-m', 'polyberg.cli', '--db', expect.any(String), 'research', 'rpc'])
    expect(options.env.POLYMARKET_PROXY_WALLET).toBeUndefined()
    expect(options.env.CLOB_API_KEY).toBeUndefined()
    expect(child.stdin.end).toHaveBeenCalledWith(JSON.stringify(request))
    child.stdout.emit('data', Buffer.from('{"market_ids":["900001"]}'))
    child.emit('close', 0)
    expect(await result).toEqual({market_ids: ['900001']})
    delete process.env.POLYMARKET_PROXY_WALLET
    delete process.env.CLOB_API_KEY
  })
  it('rejects account or shell-shaped requests before spawning', () => {
    expect(() => runResearch({operation: 'ladder', args: ['cancel']})).toThrow()
    expect(mocks.spawn).not.toHaveBeenCalled()
  })
  it('watches only the research database and research exports', () => {
    const paths = researchWatchPaths()
    expect(paths.every(path => !/context|live|generated|sessions/.test(path))).toBe(true)
    expect(paths).toContain('/synthetic-repo/reports/research')
    const watcher = {on: vi.fn(), close: vi.fn().mockResolvedValue(undefined)}
    mocks.watch.mockReturnValue(watcher)
    const contents = {id: 40, once: vi.fn()} as unknown as WebContents
    startResearchWatch(contents)
    expect(mocks.watch).toHaveBeenCalledWith(paths, expect.any(Object))
    stopResearchWatch(40)
    expect(watcher.close).toHaveBeenCalled()
  })
})

describe('PortWatch file import (M06)', () => {
  beforeEach(() => { vi.clearAllMocks() })
  const fakeChild = (reply: string) => {
    const child = Object.assign(new EventEmitter(), {
      stdout: new EventEmitter(), stderr: {resume: vi.fn()},
      stdin: Object.assign(new EventEmitter(), {end: vi.fn(() => { child.stdout.emit('data', Buffer.from(reply)); child.emit('close', 0) })}), kill: vi.fn()
    })
    return child
  }
  it('reads the picked file, strips a BOM and sends only its text and base name', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'pw-'))
    const path = join(dir, 'daily.csv')
    writeFileSync(path, '\ufeffdate,portname,n_total\n')
    expect(await readObservationFile(path)).toEqual({content: 'date,portname,n_total\n', file_name: 'daily.csv'})
    mocks.open.mockResolvedValue({canceled: false, filePaths: [path]})
    const child = fakeChild('{"import":{"file_name":"daily.csv","values_new":0},"observable_keys":[],"chokepoint":null}')
    mocks.spawn.mockReturnValue(child)
    const result = await importObservations({} as WebContents)
    expect(result).toEqual({canceled: false, files: [{file_name: 'daily.csv', import: {file_name: 'daily.csv', values_new: 0}, observable_keys: [], chokepoint: null}]})
    const sent = JSON.parse((child.stdin.end.mock.calls as unknown as string[][])[0][0])
    expect(sent).toEqual({operation: 'observations_import', content: 'date,portname,n_total\n', file_name: 'daily.csv'})
    expect((mocks.open.mock.calls[0] as unknown[]).at(-1)).toMatchObject({properties: ['openFile', 'multiSelections']})
  })
  it('imports several picked files in order, one request each, and reports a refusal without stopping (M08)', async () => {
    const dir = mkdtempSync(join(tmpdir(), 'pw-'))
    const paths = ['arrivals-of-ships.csv', 'hormuz.csv'].map(name => join(dir, name))
    for (const path of paths) writeFileSync(path, 'DateTime,Container\n')
    mocks.open.mockResolvedValue({canceled: false, filePaths: paths})
    const refused = fakeChild('{"error":"This is a PortWatch chart download"}')
    const imported = fakeChild('{"import":{"file_name":"hormuz.csv","values_new":7},"observable_keys":["portwatch:hormuz:transit_calls"],"chokepoint":"hormuz"}')
    mocks.spawn.mockReturnValueOnce(refused).mockReturnValueOnce(imported)
    expect(await importObservations({} as WebContents)).toEqual({canceled: false, files: [
      {file_name: 'arrivals-of-ships.csv', error: 'This is a PortWatch chart download'},
      {file_name: 'hormuz.csv', import: {file_name: 'hormuz.csv', values_new: 7}, observable_keys: ['portwatch:hormuz:transit_calls'], chokepoint: 'hormuz'},
    ]})
    const names = [refused, imported].map(c => JSON.parse((c.stdin.end.mock.calls as unknown as string[][])[0][0]).file_name)
    expect(names).toEqual(['arrivals-of-ships.csv', 'hormuz.csv'])
  })
  it('refuses more than the file limit before sending anything', async () => {
    mocks.open.mockResolvedValue({canceled: false, filePaths: Array.from({length: 21}, (_, i) => `/x/${i}.csv`)})
    await expect(importObservations({} as WebContents)).rejects.toThrow('Choose at most 20 files at once')
    expect(mocks.spawn).not.toHaveBeenCalled()
  })
  it('does nothing when the picker is cancelled and refuses a directory', async () => {
    mocks.open.mockResolvedValue({canceled: true, filePaths: []})
    expect(await importObservations({} as WebContents)).toEqual({canceled: true})
    expect(mocks.spawn).not.toHaveBeenCalled()
    await expect(readObservationFile(tmpdir())).rejects.toThrow('Choose a PortWatch CSV file')
  })
})
