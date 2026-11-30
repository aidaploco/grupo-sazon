// The words the chat page itself uses (not the agent's lines, which come from the API). They follow
// the conversation's language, so a candidate who switches language mid-chat sees the page follow.
export type Lang = 'es' | 'en'

export interface Copy {
  placeholder: string
  yourMessage: string
  send: string
  loading: string
  typing: string
  ended: string
  another: string
  loadFailed: string
  sendFailed: string
  refused: string
  gone: string
  call: { start: string; starting: string; live: string; hangUp: string; failed: string; micDenied: string; whileLive: string; busy: string; limit: string; waiting: string }
  start: { badge: string; title: string; lead: string; spain: string; mexico: string; cities: { es: string; mx: string }; demo: string; recruiter: string; failed: string; loading: string }
}

export const COPY: Record<Lang, Copy> = {
  es: {
    placeholder: 'Escribe tu respuesta…',
    yourMessage: 'Tu mensaje',
    send: 'Enviar',
    loading: 'Cargando…',
    typing: 'Escribiendo',
    ended: 'La conversación ha terminado. ¡Gracias!',
    another: 'Empezar otra',
    loadFailed: 'No se pudo cargar esta conversación.',
    sendFailed: 'No se pudo enviar. Pulsa Enviar para reintentar.',
    refused: 'No se pudo enviar ese mensaje. Prueba con uno más corto.',
    gone: 'Esta conversación ya no existe: sus datos se han eliminado.',
    call: {
      start: 'Hablar en lugar de escribir',
      starting: 'Conectando…',
      live: 'En llamada',
      hangUp: 'Colgar',
      failed: 'No se pudo iniciar la llamada. Puedes seguir escribiendo.',
      micDenied: 'Necesitamos el micrófono para hablar. Permítelo en el navegador o sigue escribiendo.',
      whileLive: 'Estás en una llamada: habla, o cuelga para escribir.',
      busy: 'Ya hay una llamada abierta para esta conversación. Ciérrala antes de empezar otra.',
      limit: 'Hoy ya se han hecho todas las llamadas disponibles. Puedes seguir escribiendo.',
      waiting: 'Esperando al asistente…',
    },
    start: {
      badge: '45 locales · España y México',
      title: 'Reparte con Grupo Sazón.',
      lead: 'Cuéntanos de ti en un chat de unos minutos. Sin formularios: te hacemos unas preguntas y un reclutador te contacta.',
      spain: 'Empezar en España',
      mexico: 'Empezar en México',
      cities: { es: 'Madrid, Barcelona, Valencia…', mx: 'CDMX, Guadalajara, Monterrey…' },
      demo: 'Es una demostración: usa datos inventados. ¿Eres reclutador?',
      recruiter: 'Ver candidatos',
      failed: 'No se pudo empezar. Inténtalo de nuevo.',
      loading: 'Cargando',
    },
  },
  en: {
    placeholder: 'Type your answer…',
    yourMessage: 'Your message',
    send: 'Send',
    loading: 'Loading…',
    typing: 'Typing',
    ended: 'The conversation has ended. Thank you!',
    another: 'Start another',
    loadFailed: 'This conversation could not be loaded.',
    sendFailed: 'Could not send. Press Send to try again.',
    refused: 'That message could not be sent. Try a shorter one.',
    gone: 'This conversation no longer exists: its data has been deleted.',
    call: {
      start: 'Talk instead of typing',
      starting: 'Connecting…',
      live: 'On a call',
      hangUp: 'Hang up',
      failed: 'Could not start the call. You can keep typing.',
      micDenied: 'We need your microphone to talk. Allow it in the browser, or keep typing.',
      whileLive: 'You are on a call: speak, or hang up to type.',
      busy: 'A call is already open for this conversation. Close it before starting another.',
      limit: 'All of today\'s calls have been used. You can keep typing.',
      waiting: 'Waiting for the assistant…',
    },
    start: {
      badge: '45 locations · Spain and Mexico',
      title: 'Deliver with Grupo Sazón.',
      lead: 'Tell us about yourself in a chat of a few minutes. No forms: we ask a few questions and a recruiter gets in touch.',
      spain: 'Start in Spain',
      mexico: 'Start in Mexico',
      cities: { es: 'Madrid, Barcelona, Valencia…', mx: 'CDMX, Guadalajara, Monterrey…' },
      demo: 'This is a demo: use made-up details. Are you a recruiter?',
      recruiter: 'See candidates',
      failed: 'Could not start. Please try again.',
      loading: 'Loading',
    },
  },
}

export const asLang = (value: unknown): Lang => (value === 'en' ? 'en' : 'es')
