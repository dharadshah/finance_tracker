// Owner context object and hook. The provider component is in OwnerContext.jsx
// (kept apart so React fast refresh works on that file).
import { createContext, useContext } from 'react'

export const OwnerContext = createContext()

export function useOwner() {
  return useContext(OwnerContext)
}
