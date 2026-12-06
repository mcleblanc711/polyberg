import { spawn } from 'child_process'
import { existsSync } from 'fs'
import { readFile, stat } from 'fs/promises'
import { basename, resolve } from 'path'
import chokidar, { type FSWatcher } from 'chokidar'
import { BrowserWindow, dialog, type WebContents } from 'electron'
import { MAX_OBSERVATION_FILE_BYTES, RESEARCH_IPC, validateResearchRequest, type ObservationFileResult, type ObservationImport, type ObservationImportResult } from '../../shared/research'
import { REPO_ROOT } from './repo'

export const RESEARCH_DB = resolve(process.env.POLYBERG_RESEARCH_DB || resolve(REPO_ROOT, 'data/research/research.sqlite3'))
export const RESEARCH_EXPORTS = resolve(REPO_ROOT, 'reports/research')
export const researchWatchPaths = (): string[] => [RESEARCH_DB, `${RESEARCH_DB}-wal`, `${RESEARCH_DB}-journal`, RESEARCH_EXPORTS]

export const runResearch = (input: unknown): Promise<unknown> => {
  const request = validateResearchRequest(input)
  const venv = resolve(REPO_ROOT, '.venv', process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
  const python = existsSync(venv) ? venv : process.platform === 'win32' ? 'python' : 'python3'
  return new Promise((resolveP, reject) => {
    const child = spawn(python, ['-m', 'polyberg.cli', '--db', RESEARCH_DB, 'research', 'rpc'], {
      cwd: REPO_ROOT,
      // Do not pass wallet credentials to the public process.
      env: Object.fromEntries(Object.entries(process.env).filter(([key]) =>
        !/^(POLYMARKET_|CLOB_|POLY_(ADDRESS|SIGNATURE|API|SECRET|PASSPHRASE))/.test(key)))
    })
    let stdout = ''
    const timer = setTimeout(() => { child.kill(); reject(new Error('Public research request timed out')) }, 300000)
    child.stdout.on('data', (data: Buffer) => {
      stdout += data.toString('utf8')
      if (stdout.length > 20000000) { child.kill(); reject(new Error('Research result too large')) }
    })
    // Never reflect subprocess stderr or arbitrary upstream payloads into the renderer.
    child.stderr.resume()
    child.stdin.on('error', () => undefined)
    child.on('error', () => { clearTimeout(timer); reject(new Error('Could not start research Python process')) })
    child.on('close', (code) => {
      clearTimeout(timer)
      try {
        const result = JSON.parse(stdout)
        if (code !== 0 || result.error) reject(new Error(result.error || 'Research operation failed'))
        else resolveP(result)
      } catch { reject(new Error('Invalid research subprocess response')) }
    })
    child.stdin.end(JSON.stringify(request))
  })
}

// A PortWatch file the user picked (M06). Polyberg never downloads PortWatch data: the user
// downloads the CSV in a browser and chooses it here. Only its text and base name travel on.
export const readObservationFile = async (path: string): Promise<{content: string; file_name: string}> => {
  const info = await stat(path)
  if (!info.isFile()) throw new Error('Choose a PortWatch CSV file')
  if (info.size > MAX_OBSERVATION_FILE_BYTES) throw new Error('The file is larger than 32 MB')
  return {content: (await readFile(path, 'utf8')).replace(/^\ufeff/, ''), file_name: basename(path)}
}

// Several files may be picked (M08: one chart download per chokepoint). Each imports in its own
// request and transaction, in order; a refused file is reported and the rest still import.
export const MAX_OBSERVATION_FILES = 20
export const importObservations = async (contents: WebContents): Promise<ObservationImportResult> => {
  const options = {title: 'Import PortWatch CSVs', properties: ['openFile' as const, 'multiSelections' as const],
    filters: [{name: 'CSV', extensions: ['csv']}]}
  const owner = BrowserWindow.fromWebContents(contents)
  const picked = owner ? await dialog.showOpenDialog(owner, options) : await dialog.showOpenDialog(options)
  if (picked.canceled || picked.filePaths.length === 0) return {canceled: true}
  if (picked.filePaths.length > MAX_OBSERVATION_FILES) throw new Error(`Choose at most ${MAX_OBSERVATION_FILES} files at once`)
  const files: ObservationFileResult[] = []
  for (const path of picked.filePaths) {
    try {
      const file = await readObservationFile(path)
      const result = await runResearch({operation: 'observations_import', ...file}) as {import: ObservationImport; observable_keys: string[]; chokepoint: string | null}
      files.push({file_name: file.file_name, import: result.import, observable_keys: result.observable_keys, chokepoint: result.chokepoint ?? null})
    } catch (e) {
      files.push({file_name: basename(path), error: e instanceof Error ? e.message : String(e)})
    }
  }
  return {canceled: false, files}
}

const watchers = new Map<number, FSWatcher>()
export const startResearchWatch = (contents: WebContents): void => {
  if (watchers.has(contents.id)) return
  const watcher = chokidar.watch(researchWatchPaths(), { ignoreInitial: true, awaitWriteFinish: { stabilityThreshold: 150, pollInterval: 50 } })
  watchers.set(contents.id, watcher)
  watcher.on('all', (_event, path) => {
    // SQLite rollback journals are removed after commit; other events cover DB and published exports.
    if (!contents.isDestroyed() && !path.includes('.research-export-')) contents.send(RESEARCH_IPC.changed)
  })
  contents.once('destroyed', () => stopResearchWatch(contents.id))
}
export const stopResearchWatch = (id: number): void => {
  void watchers.get(id)?.close()
  watchers.delete(id)
}
