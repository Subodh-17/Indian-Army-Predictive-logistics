import { useApp } from '../state'
import { Btn, PageHeader, Panel } from '../components/ui'

export default function NotFound() {
  const { route, go } = useApp()
  return (
    <div>
      <PageHeader title="Page not found" subtitle="The requested route does not match any view in this console." />
      <Panel title="Unknown path">
        <div className="space-y-3 py-2" data-testid="not-found-panel">
          <p className="text-base text-soft m-0">
            No workspace view exists for <code className="font-mono text-act">{route.pathname}</code>.
          </p>
          <div>
            <Btn primary onClick={() => go('dash')} data-testid="not-found-home">
              Return to Dashboard
            </Btn>
          </div>
        </div>
      </Panel>
    </div>
  )
}
