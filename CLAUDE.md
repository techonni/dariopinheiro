# dariopinheiro.com

Site em francês dedicado ao ranking Billboard Hot 100. Astro 7, estático, alojado no Cloudflare Pages (publica a branch main a cada push). Domínio: dariopinheiro.com.

- Responder ao Dário em português, com palavras simples. Não inventar dados.
- A página inicial mostra as 100 músicas, com links para Apple Music.
- O workflow .github/workflows/billboard.yml atualiza src/data/billboard.json todos os dias às 06:00 UTC e também pode ser iniciado manualmente.
- Os links Apple Music ficam guardados em src/data/apple-music.json.
- Commits: autor Dario Pinheiro <bot@zunrel.invalid>.
- Publicar: npm run build, enviar para main e verificar https://dariopinheiro.com.
