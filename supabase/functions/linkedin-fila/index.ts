// Funcao "linkedin-fila": a unica porta do notebook (Acer) para o banco.
//  GET  -> lista vagas do LinkedIn com botao externo ainda sem link de candidatura (fila)
//  POST -> recebe os links lidos pelo notebook: {"resultados":[{"job_id":"...","link":"https://..."|null}]}
// Autenticacao: cabecalho x-acer-token igual ao segredo ACER_TOKEN. O notebook nao tem nenhuma
// chave do Supabase: so consegue ler esta fila e gravar links.

const ACER = Deno.env.get("ACER_TOKEN") ?? "";
const SB_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SB_KEY = Deno.env.get("GARIMPO_SECRET_KEY") ?? "";
const TG_TOKEN = Deno.env.get("TELEGRAM_TOKEN") ?? "";
const TG_CHAT = Deno.env.get("TELEGRAM_CHAT_ID") ?? "";

function sb(caminho: string, init: RequestInit = {}) {
  const h: Record<string, string> = {
    apikey: SB_KEY,
    "content-type": "application/json",
    ...(init.headers as Record<string, string> ?? {}),
  };
  if (SB_KEY.startsWith("eyJ")) h.Authorization = `Bearer ${SB_KEY}`;
  return fetch(`${SB_URL}/rest/v1/${caminho}`, { ...init, headers: h });
}

const json = (d: unknown, status = 200) =>
  new Response(JSON.stringify(d), { status, headers: { "content-type": "application/json" } });

Deno.serve(async (req) => {
  if (!ACER || req.headers.get("x-acer-token") !== ACER) return json({ erro: "nao autorizado" }, 401);

  if (req.method === "GET") {
    const desde = new Date(Date.now() - 7 * 864e5).toISOString();
    const r = await sb(
      "linkedin_vagas?select=job_id,link_linkedin,titulo,empresa" +
        "&tipo_botao=in.(externa,desconhecida)&link_candidatura=is.null&tentativas=lt.3" +
        `&encontrado_em=gte.${desde}&order=encontrado_em.desc&limit=40`,
    );
    return json(r.ok ? await r.json() : [], r.ok ? 200 : 500);
  }

  if (req.method === "POST") {
    let corpo: any = {};
    try { corpo = await req.json(); } catch { return json({ erro: "json invalido" }, 400); }
    // Avisos do notebook -> Telegram (no maximo 1 de cada tipo a cada 6 h; tabela robo_alertas)
    const AVISOS: Record<string, string> = {
      login_expirado: "⚠️ Notebook: o login do LinkedIn expirou. No Acer, rode:\n" +
        "cd ~/garimpo && uv run python linkedin_links.py --login",
      botao_mudou: "⚠️ Notebook: o link do botao \"Candidatar-se\" nao foi encontrado na maioria das vagas " +
        `(${corpo.achados ?? "?"} de ${corpo.total ?? "?"}). O formato do botao no LinkedIn pode ter mudado.`,
    };
    if (typeof corpo.aviso === "string" && AVISOS[corpo.aviso] && TG_TOKEN && TG_CHAT) {
      const tipo = `acer_${corpo.aviso}`;
      const ult = await sb(`robo_alertas?tipo=eq.${tipo}&select=enviado_em`).then((x) => x.json()).catch(() => []);
      const recente = ult?.[0] && Date.now() - new Date(ult[0].enviado_em).getTime() < 6 * 3600e3;
      if (!recente) {
        await fetch(`https://api.telegram.org/bot${TG_TOKEN}/sendMessage`, {
          method: "POST", headers: { "content-type": "application/json" },
          body: JSON.stringify({ chat_id: TG_CHAT, text: AVISOS[corpo.aviso] }),
        });
        await sb("robo_alertas?on_conflict=tipo", {
          method: "POST", headers: { Prefer: "resolution=merge-duplicates,return=minimal" },
          body: JSON.stringify({ tipo, enviado_em: new Date().toISOString(), texto: AVISOS[corpo.aviso] }),
        });
      }
      return json({ ok: true, enviado: !recente });
    }
    const lista = Array.isArray(corpo.resultados) ? corpo.resultados.slice(0, 100) : [];
    let ok = 0;
    for (const r of lista) {
      const id = String(r.job_id ?? "").replace(/\D/g, "");
      if (!id) continue;
      const agora = new Date().toISOString();
      let patch: Record<string, unknown>;
      if (typeof r.link === "string" && /^https?:\/\//.test(r.link)) {
        const dominio = new URL(r.link).hostname.toLowerCase();
        patch = { link_candidatura: r.link.slice(0, 2000), dominio, e_gupy: dominio.endsWith("gupy.io"),
                  link_lido_em: agora, erro: null };
      } else {
        const atual = await sb(`linkedin_vagas?job_id=eq.${id}&select=tentativas`).then((x) => x.json());
        patch = { tentativas: (atual?.[0]?.tentativas ?? 0) + 1, link_lido_em: agora,
                  erro: String(r.erro ?? "link nao encontrado").slice(0, 300) };
      }
      const u = await sb(`linkedin_vagas?job_id=eq.${id}`, {
        method: "PATCH", headers: { Prefer: "return=minimal" }, body: JSON.stringify(patch),
      });
      if (u.ok) ok++;
    }
    return json({ gravados: ok });
  }

  return json({ erro: "metodo nao suportado" }, 405);
});
