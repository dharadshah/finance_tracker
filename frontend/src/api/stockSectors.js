import client from './client'
import { SECTOR_API } from '../constants/stocks'

// Target, invested share, gap and current value per sector, plus each stock's sector
export async function getSectorAllocation(owner) {
  const res = await client.get(SECTOR_API.ALLOCATION, { params: { owner } })
  return res.data
}

// targets: { sector: pct } for all sectors, adding up to 100
export async function saveSectorTargets(owner, targets) {
  const res = await client.put(SECTOR_API.TARGETS, { targets }, { params: { owner } })
  return res.data
}

// sector null goes back to the suggested sector
export async function setStockSector(owner, symbol, sector) {
  const res = await client.put(SECTOR_API.ASSIGN(symbol), { sector }, { params: { owner } })
  return res.data
}
