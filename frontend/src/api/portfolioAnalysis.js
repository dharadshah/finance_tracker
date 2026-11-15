import client from './client'
import { ANALYSIS_API } from '../constants/portfolioAnalysis'

export async function getAnalysis(asset, owner, benchmark) {
  const res = await client.get(ANALYSIS_API.ANALYSIS(asset), { params: { owner, benchmark } })
  return res.data
}

export async function getPriceHistory(asset, owner, name, years) {
  const res = await client.get(ANALYSIS_API.PRICE_HISTORY(asset), { params: { owner, name, years } })
  return res.data
}

export async function refreshMarketData() {
  const res = await client.post(ANALYSIS_API.REFRESH, null, { timeout: 600000 })
  return res.data
}

export async function getMarketDataStatus() {
  const res = await client.get(ANALYSIS_API.STATUS)
  return res.data
}
