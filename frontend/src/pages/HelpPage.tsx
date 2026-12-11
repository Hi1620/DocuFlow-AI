import { BookOpenCheck, CircleHelp, Search } from 'lucide-react'
import { useState } from 'react'
import { PageHeader } from '../components/common/PageHeader'
import { Card } from '../components/ui/card'

const helpSections = [
  {
    title: 'Getting started',
    content:
      'Use Overview to monitor saved purchase order records. All Documents provides search, status, date and sort filters for operational history.',
  },
  {
    title: 'Reviewing extracted information',
    content:
      'Open a document and save its extracted fields before deciding. Compare buyer, supplier, line items and totals against the source PDF.',
  },
  {
    title: 'Approval and Excel export',
    content:
      'Approval remains a human review step in the existing application. Excel exports are available there for approved documents.',
  },
  {
    title: 'Local AI and workspace status',
    content:
      'The sidebar reads backend, database, Ollama model and available-memory status from the local API. A model can be installed while memory is still insufficient for inference.',
  },
  {
    title: 'Privacy and data storage',
    content:
      'The React dashboard uses the local FastAPI service on this computer. It does not send documents to external AI services or load PDF previews automatically.',
  },
  {
    title: 'Benchmarks and business impact',
    content:
      'Benchmark measurements are shown separately from operational records. Time comparisons appear only when the backend has a valid manual/AI pair.',
  },
]

export function HelpPage() {
  const [query, setQuery] = useState('')
  const filtered = helpSections.filter((section) =>
    `${section.title} ${section.content}`.toLowerCase().includes(query.toLowerCase()),
  )
  return (
    <div className="page-content">
      <PageHeader
        title="Help center"
        description="Short guidance for the local document operations workspace."
      />
      <div className="help-layout">
        <Card className="help-intro">
          <span className="help-intro__icon" aria-hidden="true">
            <BookOpenCheck size={20} />
          </span>
          <h2>Working with DocuFlow</h2>
          <p>
            The current React phase provides live operational metrics, benchmark
            summaries and document history. Document upload and review continue in
            the Streamlit fallback until the next frontend phase.
          </p>
          <span className="help-local-label">
            <span className="help-local-label__dot" aria-hidden="true" />
            Local workspace
          </span>
        </Card>
        <Card className="help-list">
          <div className="section-heading">
            <div>
              <h2>Topics</h2>
              <p>Choose a section to expand</p>
            </div>
            <CircleHelp size={17} aria-hidden="true" className="muted-icon" />
          </div>
          <label className="field-control" style={{ marginTop: 12 }}>
            <span>Search knowledge base</span>
            <span className="input-with-icon">
              <Search size={15} aria-hidden="true" />
              <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search help topics" />
            </span>
          </label>
          <div className="help-accordions">
            {filtered.map((section, index) => (
              <details key={section.title} open={index === 0}>
                <summary>{section.title}</summary>
                <p>{section.content}</p>
              </details>
            ))}
            {!filtered.length ? <p>No help topics match this search.</p> : null}
          </div>
        </Card>
      </div>
    </div>
  )
}
