import type { AsyncDuckDBConnection } from '@duckdb/duckdb-wasm';
import { demoMode } from './config';

let connectionPromise: Promise<AsyncDuckDBConnection> | null = null;

function assetUrl(name: string): string {
  const base = import.meta.env.BASE_URL || '/';
  return new URL(`${base}demo/tables/${name}`, window.location.href).href;
}

async function connect(): Promise<AsyncDuckDBConnection> {
  const duckdb = await import('@duckdb/duckdb-wasm');
  const [{ default: moduleUrl }, { default: workerUrl }] = await Promise.all([
    import('@duckdb/duckdb-wasm/dist/duckdb-mvp.wasm?url'),
    import('@duckdb/duckdb-wasm/dist/duckdb-browser-mvp.worker.js?url'),
  ]);
  const bundle = await duckdb.selectBundle({
    mvp: { mainModule: moduleUrl, mainWorker: workerUrl },
  });
  if (!bundle.mainWorker) throw new Error('DuckDB-WASM bundle has no worker');
  const worker = new Worker(bundle.mainWorker);
  const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(), worker);
  await db.instantiate(bundle.mainModule);
  const connection = await db.connect();
  for (const table of ['obs_numeric', 'metric', 'source_precedence', 'lab_observation', 'lab_panel']) {
    const file = `${table}.parquet`;
    await db.registerFileURL(file, assetUrl(file), duckdb.DuckDBDataProtocol.HTTP, false);
    await connection.query(
      `CREATE TABLE ${table} AS SELECT * FROM read_parquet('${file}')`,
    );
  }
  await connection.query(`
    CREATE OR REPLACE VIEW obs_numeric_preferred AS
    SELECT
      o.obs_id,
      o.metric_id,
      o.ts,
      o.granularity,
      o.value,
      o.unit,
      o.source_system,
      o.device_id,
      o.quality
    FROM obs_numeric AS o
    LEFT JOIN source_precedence AS sp ON sp.source_system = o.source_system
    QUALIFY ROW_NUMBER() OVER (
      PARTITION BY o.metric_id, o.granularity, CAST(o.ts AT TIME ZONE 'UTC' AS DATE)
      ORDER BY COALESCE(sp.rank, 99) ASC, o.quality DESC NULLS LAST, o.ts DESC, o.obs_id DESC
    ) = 1
  `);
  return connection;
}

export async function queryDemo<T>(sql: string): Promise<T[]> {
  if (!demoMode) throw new Error('DuckDB-WASM demo is not enabled');
  connectionPromise ??= connect().catch((err) => {
    connectionPromise = null;
    throw err;
  });
  const connection = await connectionPromise;
  const table = await connection.query(sql);
  return table.toArray().map((row) => {
    const value = row as unknown as { toJSON?: () => Record<string, unknown> };
    return (value.toJSON ? value.toJSON() : { ...row }) as T;
  });
}
