// Local Postgres for the offline demo: real PostgreSQL (PGlite) behind the
// regular Postgres wire protocol, so the backend runs unchanged.
// Supabase remains the production database — this is only a convenience.
import { PGlite } from '@electric-sql/pglite'
import { PGLiteSocketServer } from '@electric-sql/pglite-socket'

const port = Number(process.env.PGPORT || 5433)
const dataDir = process.env.PGDATA || './data'

const db = await PGlite.create({ dataDir })
const server = new PGLiteSocketServer({ db, port, host: '127.0.0.1' })
await server.start()
console.log(`[devdb] postgres listening on 127.0.0.1:${port} (data in ${dataDir})`)

const shutdown = async () => {
  try { await server.stop() } catch {}
  try { await db.close() } catch {}
  process.exit(0)
}
process.on('SIGINT', shutdown)
process.on('SIGTERM', shutdown)
