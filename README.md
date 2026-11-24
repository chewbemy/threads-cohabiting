# Bot Threads – Cohabiting 101

Stesso motore dei bot di ChiaraBoutiqueArte e 8workouts, con voce, temi ed emoji di Cohabiting 101.

- **Temi**: faccende senza contare i punti, soldi in coppia, spazi e tempo per sé, piccole conversazioni che evitano grandi litigi, i primi mesi sotto lo stesso tetto, cibo e piano settimanale, piccoli rituali, coppie LGBTQ+ a casa, coppie trans a casa.
- **Formati**: piccolo sistema, errore comune, "dillo così", mito e verità, mini checklist, scena di vita a due, domanda aperta.
- **Voce**: amica saggia e calma, inclusiva, in inglese semplice. Mai stereotipi di genere.
- **Emoji**: da 1 a 3 per post, solo 🧡 💚 🏡 🌿 🔑.
- **Un post su due** va in una community (Marriage Threads, Gay Threads; LGBTQ+ e Trans pronte ma spente).
- **Un post su tre** riceve un primo commento con il link agli stampabili gratuiti: https://cohabiting101.com/free/
- **Avvio graduale**: 5, 8, 11, 14, 17, 20 post nei primi sei giorni, poi 24 al giorno; link nei commenti dal terzo giorno.
- **Post fantasma**: una domanda leggera sulla convivenza ogni 24 ore.

## Messa in funzione

1. Repository privato `threads-cohabiting` su GitHub (la cartella `.github` si aggiunge dal sito di GitHub).
2. Token Threads dell'account cohabiting: nella stessa app Meta, *Ruoli dell'app* → aggiungi l'account come **Tester di Threads**, accetta l'invito dall'app Threads (Impostazioni → Account → Autorizzazioni dei siti web → Inviti), genera il token e controllalo con `./token.sh`.
3. Secrets: `ANTHROPIC_API_KEY`, `THREADS_ACCESS_TOKEN` (quello di cohabiting), `GH_PAT` (fine-grained, solo questo repository, Secrets: Read and write).
4. Prova: Actions → Threads post → Run workflow con **dry_run**.
5. cron-job.org: clona il job di 8workouts e cambia l'URL in
   `https://api.github.com/repos/chewbemy/threads-cohabiting/actions/workflows/post.yml/dispatches`

## Da verificare

`Marriage Threads` e `Gay Threads` compaiono su Threads. Controlla nell'app se esistono `LGBTQ+ Threads` e `Trans Threads`: se sì, in `config.json` → `communities` togli `"active": false`.

## Modifiche frequenti (`config.json`)

- `products`: il link nei commenti. La guida a $27 (`playbook`) è pronta ma spenta: accendila per alternarla agli stampabili gratuiti.
- `link_every`, `pillars`, `formats`, `voice`, `rules`, `emoji.palette`, `ramp`.
