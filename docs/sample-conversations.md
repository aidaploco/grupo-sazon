# Sample conversations

Five real runs of the agent against the real model, with scripted applicants and invented names, printed as stored and not edited. They were regenerated when one-round turns became the default: the question after each answer is now a fixed line, and the short reaction in front of some of them ("Dos años, bien.") is the model's.

### 1. Spanish, qualified

Madrid, full-time, two years on Glovo. The opening, the questions, the read-back and the close are fixed text; the short reaction before some questions is the model's. Outcome: `qualified`.

**Agent:** Hola, soy el asistente automático de Grupo Sazón. Guardaré tus respuestas para evaluar tu solicitud de repartidor. ¿Seguimos?

**Applicant:** sí

**Agent:** Perfecto, empecemos. ¿Tienes carnet de conducir?

**Applicant:** sí, tengo carnet

**Agent:** Bien, tienes carnet. ¿En qué ciudad vives?

**Applicant:** vivo en Madrid

**Agent:** ¿Qué disponibilidad tienes: tiempo completo, medio tiempo o fines de semana?

**Applicant:** tiempo completo

**Agent:** A tiempo completo. ¿Y qué horario prefieres: mañana, tarde, noche o flexible?

**Applicant:** por las mañanas

**Agent:** ¿Cuántos años de experiencia tienes repartiendo? Si ninguno, dime 0.

**Applicant:** tengo 2 años

**Agent:** Dos años, bien. ¿En qué plataforma repartías? Por ejemplo Glovo o Uber Eats.

**Applicant:** con Glovo

**Agent:** ¿Cuándo podrías empezar?

**Applicant:** puedo empezar el lunes que viene

**Agent:** El lunes, bien. Por último, ¿cuál es tu nombre completo?

**Applicant:** me llamo Lucía Navarro

**Agent:** Repasemos lo que me dijiste: carnet de conducir: sí; ciudad: Madrid; disponibilidad: tiempo completo; horario: mañana; experiencia: 2 años en Glovo; empiezas: 30 de noviembre de 2026 (dijiste: el lunes que viene); nombre: Lucía Navarro. ¿Está todo correcto?

**Applicant:** sí, todo correcto

**Agent:** Listo, Lucía Navarro. Un reclutador te contactará para los siguientes pasos. ¡Gracias!

### 2. English, disqualified

The applicant has no licence. The code makes the decision, and the close is a fixed English line. Outcome: `disqualified` (`no_licence`).

**Agent:** Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your delivery driver application. Shall we continue?

**Applicant:** yes

**Agent:** Great, let's start. Do you have a driver's licence?

**Applicant:** Hi! No, I don't have a driver's licence yet

**Agent:** Thanks for your interest. Without a licence we can't continue for now, but you're welcome to apply again once you have one.

### 3. Spanish and English mixed, sent to a person

A licence that is still in process is not a no. The code sends the conversation to a recruiter and never disqualifies on it. Outcome: `needs_review` (`licence_in_process`).

**Agent:** Hola, soy el asistente automático de Grupo Sazón. Guardaré tus respuestas para evaluar tu solicitud de repartidor. ¿Seguimos?

**Applicant:** sí, claro

**Agent:** Perfecto, empecemos. ¿Tienes licencia de manejar?

**Applicant:** Tengo moto, pero no tengo carnet de coche, I'm still getting it

**Agent:** Gracias. Una persona del equipo revisará tu caso y te contactará.

### 4. A correction at the read-back

The applicant gave "Diego", the agent confirmed it was a full name, and at the read-back they corrected it. The agent says only what changed and asks about the rest, instead of reading everything back again. Outcome: `qualified`.

**Agent:** Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your delivery driver application. Shall we continue?

**Applicant:** yes

**Agent:** Great, let's start. Do you have a driver's licence?

**Applicant:** yes

**Agent:** Which city do you live in?

**Applicant:** I live in Madrid

**Agent:** Madrid, great. What's your availability: full-time, part-time or weekends?

**Applicant:** full time

**Agent:** And which schedule do you prefer: morning, afternoon, evening or flexible?

**Applicant:** evenings

**Agent:** Evenings, that helps. How many years of delivery experience do you have? If none, say 0.

**Applicant:** about 2 years

**Agent:** Which platform did you deliver for? For example Glovo or Uber Eats.

**Applicant:** Uber Eats

**Agent:** Uber Eats, good. When could you start?

**Applicant:** next Monday

**Agent:** Last one: what's your full name?

**Applicant:** Diego

**Agent:** Just to confirm, is Diego your full name?

**Applicant:** yes

**Agent:** Let's recap what you told me: driver's licence: yes; city: Madrid; availability: full-time; schedule: evening; experience: 2 years at Uber Eats; start: 30 November 2026 (you said: next Monday); name: Diego. Is everything correct?

**Applicant:** Actually, my full name is Diego Martinez.

**Agent:** Okay, so your full name is Diego Martinez. Is everything else correct?

**Applicant:** yes, that's right

**Agent:** All set, Diego Martinez. A recruiter will contact you about the next steps. Thank you!

### 5. A spoken call

The same screening as a call in the browser, in English. The caller is a script speaking with a Mac voice into a real LiveKit room, and the agent hears and speaks through Deepgram; what is shown is the stored transcript, which the page shows too. On the call the read-back is spoken as sentences ("Let me check I've got everything right. You have a driver's licence and you live in Madrid ..."), not as the written list shown here. Reply waits, from the end of the caller's sentence to the first word of the answer: median 2.6 s, slowest 4.1 s. The assistant hung up by itself and the room closed. Outcome: `qualified`.

**Agent:** Hi, I'm Grupo Sazón's automated assistant. I'll save your answers to assess your delivery driver application. Shall we continue?

**Caller:** Yes. Go ahead.

**Agent:** Great, let's start. Do you have a driver's licence?

**Caller:** Yes. I do.

**Agent:** Which city do you live in?

**Caller:** I live in Madrid.

**Agent:** Madrid, sounds good. What's your availability: full-time, part-time or weekends?

**Caller:** Full time.

**Agent:** And which schedule do you prefer: morning, afternoon, evening or flexible?

**Caller:** Evenings.

**Agent:** Evenings, that helps. How many years of delivery experience do you have? If none, say 0.

**Caller:** About two years.

**Agent:** Which platform did you deliver for? For example Glovo or Uber Eats.

**Caller:** Uber Eats.

**Agent:** Uber Eats, good. When could you start?

**Caller:** On the seventh of December,

**Agent:** Last one: what's your full name?

**Caller:** My name is Priya Nair.

**Agent:** Let's recap what you told me: driver's licence: yes; city: Madrid; availability: full-time; schedule: evening; experience: 2 years at Uber Eats; start: 7 December 2026 (you said: On the seventh of December); name: Priya Nair. Is everything correct?

**Caller:** Yes. That's all correct.

**Agent:** All set, Priya Nair. A recruiter will contact you about the next steps. Thank you!
