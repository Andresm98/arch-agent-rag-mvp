export default defineNuxtPlugin(async () => {
  const supabase = useSupabase()
  const { session, ready } = useSession()

  const { data } = await supabase.auth.getSession()
  session.value = data.session
  ready.value = true

  supabase.auth.onAuthStateChange((_event, s) => {
    session.value = s
  })
})
