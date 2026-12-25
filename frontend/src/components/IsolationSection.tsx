import { useEffect, useRef, useState, type FormEvent } from 'react'
import { modelsPath, trainIsolationForest, type ModelCandidate, type ModelInventory, type ModelRequest } from '../api/isolation'
import { useReading } from '../hooks/useIntelligence'
import { timestamp } from './format'
import { Status } from './Status'
import { AnalysisState } from './IntelligenceSections'
import { IsolationResults } from './IsolationResults'

function OlderCandidate({ version, refresh }: { version: string; refresh: number }) {
  const reading = useReading<ModelCandidate>(modelsPath + '/' + version, refresh)
  return reading.kind === 'ready' ? <IsolationResults candidate={reading.data} refresh={refresh} />
    : <AnalysisState reading={reading} subject="selected model candidate" />
}

export function IsolationSection({ refresh }: { refresh: number }) {
  const [revision, setRevision] = useState(0)
  const inventory = useReading<ModelInventory>(modelsPath, refresh + revision)
  const [selected, setSelected] = useState('')
  const [configuration, setConfiguration] = useState<ModelRequest>({
    seed: 42, estimators: 100, max_samples: 256, contamination: 'auto',
  })
  const [contamination, setContamination] = useState('auto')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const controller = useRef<AbortController | null>(null)
  useEffect(() => () => controller.current?.abort(), [])

  async function train(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (inventory.kind !== 'ready' || !inventory.data.training_available || controller.current) return
    const current = new AbortController()
    controller.current = current
    setPending(true)
    setError('')
    try {
      await trainIsolationForest({
        ...configuration, contamination: contamination === 'auto' ? 'auto' : Number(contamination),
      }, AbortSignal.any([current.signal, AbortSignal.timeout(185_000)]))
      setSelected('')
    } catch (failure) {
      if (!current.signal.aborted) setError(failure instanceof Error ? failure.message : 'Training failed.')
    } finally {
      controller.current = null
      if (!current.signal.aborted) {
        setPending(false)
        setRevision(value => value + 1)
      }
    }
  }

  return <section className="section" aria-labelledby="isolation-forest">
    <div className="section-heading">
      <h2 id="isolation-forest">Isolation Forest</h2><Status tone="warn">Operational alerts disabled</Status>
    </div>
    <AnalysisState reading={inventory} subject="Isolation Forest pipeline" />
    {inventory.kind === 'ready' && <>
      <p className="analysis-note">Pipeline ready for experimental candidates. Each build is started explicitly.</p>
      {!inventory.data.training_available && <p className="reading-state empty">Build a statistical candidate with a usable general training profile first.</p>}
      <form className="panel analysis-panel workload-form" onSubmit={train}>
        <label>Seed
          <input type="number" min="0" max="4294967295" required value={configuration.seed}
            onChange={event => setConfiguration({ ...configuration, seed: Number(event.target.value) })} disabled={pending} />
        </label>
        <label>Estimators
          <input type="number" min="25" max="256" required value={configuration.estimators}
            onChange={event => setConfiguration({ ...configuration, estimators: Number(event.target.value) })} disabled={pending} />
        </label>
        <label>Samples per tree
          <input type="number" min="64" max="1024" required value={configuration.max_samples}
            onChange={event => setConfiguration({ ...configuration, max_samples: Number(event.target.value) })} disabled={pending} />
        </label>
        <label>Contamination
          <input type="text" required value={contamination} onChange={event => setContamination(event.target.value.trim())} disabled={pending} />
        </label>
        <button className="analysis-refresh" type="submit"
          disabled={pending || inventory.data.training_in_progress || !inventory.data.training_available}>
          {pending || inventory.data.training_in_progress ? 'Training candidate…' : 'Train experimental candidate'}
        </button>
      </form>
      {(pending || inventory.data.training_in_progress) && <p className="reading-state" role="status">Training runs in a separate local process.</p>}
      {error && <p className="reading-state error" role="alert">{error}</p>}
      {inventory.data.latest ? <>
        {inventory.data.candidates.length > 1 && <div className="workload-form">
          <label>Model candidate
            <select value={selected} onChange={event => setSelected(event.target.value)}>
              <option value="">Latest · {timestamp(inventory.data.latest.created_at_utc)}</option>
              {inventory.data.candidates.slice(1).map(item => <option key={item.version} value={item.version}>{timestamp(item.created_at_utc)}</option>)}
            </select>
          </label>
        </div>}
        {selected ? <OlderCandidate version={selected} refresh={refresh + revision} /> :
          <IsolationResults candidate={inventory.data.latest} refresh={refresh + revision} />}
      </> : <p className="reading-state empty" role="status">No Isolation Forest candidate has been trained.</p>}
    </>}
  </section>
}
