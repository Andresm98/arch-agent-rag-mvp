import { createClient, type Session, type SupabaseClient } from '@supabase/supabase-js'

let client: SupabaseClient | null = null

export function useSupabase(): SupabaseClient {
  if (!client) {
    const { supabaseUrl, supabaseAnonKey } = useRuntimeConfig().public
    client = createClient(supabaseUrl, supabaseAnonKey)
  }
  return client
}

export function useSession() {
  const session = useState<Session | null>('session', () => null)
  const ready = useState('session-ready', () => false)
  return { session, ready }
}
