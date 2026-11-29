import { useState } from 'react'
import { OwnerContext } from './owner'

export function OwnerProvider({ children }) {
  const [owner, setOwner] = useState('Dhara')
  return (
    <OwnerContext.Provider value={{ owner, setOwner }}>
      {children}
    </OwnerContext.Provider>
  )
}
