/**
 * garimpo · respostas de recrutadores (Google Apps Script, roda na sua conta Google, sem custo).
 *
 * A cada 5 minutos pega os e-mails NOVOS que os seus filtros ja colocaram em
 *   Emprego/Empresas/…  e  Emprego/Plataformas/…   (e no marcador "garimpo", para marcar algo a mao)
 * e envia cada um para a funcao "email-resposta" do Supabase, que classifica (Cloudflare Workers AI)
 * e manda a sugestao no Telegram. O nome do marcador vai junto (ex.: Emprego/Empresas/Ambev) como pista.
 * Ficam de fora: Emprego/Empregador, Emprego/Currículo, os marcadores so de ruido (newsletters e
 * notificacoes do LinkedIn, alertas do Google) e remetentes de alertas de vagas/newsletters.
 *
 * Configuracao (uma vez):
 *  1. Configuracoes do projeto (engrenagem) > Propriedades do script > adicionar:
 *       SEGREDO = o mesmo valor do secret EMAIL_SEGREDO do GitHub
 *  2. Selecione a funcao "instalar" e clique em Executar (autorize o acesso ao Gmail).
 *  3. Para testar na hora: selecione "verificarEmails" e Executar.
 */

const URL_FUNCAO = 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/email-resposta';
const INCLUIR = ['Emprego/Empresas/', 'Emprego/Plataformas/'];
const MARCADOR_MANUAL = 'garimpo';
const MARCADORES_RUIDO = [
  'Emprego/Plataformas/Linkedin/Newsletters', 'Emprego/Plataformas/Linkedin/Notificações',
  'Emprego/Plataformas/Linkedin/Groups', 'Emprego/Plataformas/Linkedin/Segurança',
  'Emprego/Plataformas/Linkedin/Talk Message', 'Emprego/Plataformas/Google',
];
// remetentes de alertas/newsletters: nem saem da sua conta
const REMETENTE_RUIDO = /jobalert|job-?listings|jobs-listings|career-interests|newsletter|digest|notify|notifications?-noreply|marketing|promo|alerta/i;
const MAX_CONVERSAS = 100;       // por execucao
const DIAS_INICIAIS = 2;         // na primeira vez, olha so os ultimos 2 dias

/** Marcador da conversa que interessa ao garimpo (ou null). */
function marcadorDoGarimpo(nomes) {
  for (let i = 0; i < nomes.length; i++) {
    const n = nomes[i];
    if (MARCADORES_RUIDO.indexOf(n) >= 0) continue;
    if (n === MARCADOR_MANUAL) return n;
    for (let j = 0; j < INCLUIR.length; j++) if (n.indexOf(INCLUIR[j]) === 0) return n;
  }
  return null;
}

function verificarEmails() {
  const props = PropertiesService.getScriptProperties();
  const segredo = props.getProperty('SEGREDO');
  if (!segredo) throw new Error('Falta a propriedade do script SEGREDO (veja o topo do arquivo).');

  const ultimo = Number(props.getProperty('ULTIMO') || 0);   // data (ms) do ultimo e-mail tratado
  const desde = ultimo ? Math.floor(ultimo / 1000) - 3600 : Math.floor((Date.now() - DIAS_INICIAIS * 864e5) / 1000);
  const eu = (Session.getEffectiveUser().getEmail() || '').toLowerCase();
  const inicio = Date.now();   // tudo que chegou antes da busca foi visto

  // busca so por data (rapida) e filtra pelos marcadores de cada conversa (evita nomes com acento na busca)
  const mensagens = [];
  GmailApp.search('after:' + desde + ' -in:sent -in:chats -in:spam -in:trash', 0, MAX_CONVERSAS).forEach(function (t) {
    const marcador = marcadorDoGarimpo(t.getLabels().map(function (l) { return l.getName(); }));
    if (!marcador) return;
    t.getMessages().forEach(function (m) {
      const de = m.getFrom() || '';
      if (m.getDate().getTime() <= ultimo) return;           // ja tratado
      if (eu && de.toLowerCase().indexOf(eu) >= 0) return;   // enviado por voce
      if (REMETENTE_RUIDO.test(de)) return;                  // alerta / newsletter
      mensagens.push({ m: m, marcador: marcador });
    });
  });
  mensagens.sort(function (a, b) { return a.m.getDate() - b.m.getDate(); });

  let maior = ultimo, enviados = 0, falhou = false;
  for (let i = 0; i < mensagens.length; i++) {
    const m = mensagens[i].m;
    const resp = UrlFetchApp.fetch(URL_FUNCAO, {
      method: 'post',
      contentType: 'application/json',
      headers: { 'x-garimpo-segredo': segredo },
      payload: JSON.stringify({
        message_id: m.getId(),
        de: m.getFrom(),
        assunto: m.getSubject(),
        data: m.getDate().toISOString(),
        marcador: mensagens[i].marcador,
        corpo: (m.getPlainBody() || '').slice(0, 8000),
      }),
      muteHttpExceptions: true,
    });
    const codigo = resp.getResponseCode();
    if (codigo >= 200 && codigo < 300) {
      maior = Math.max(maior, m.getDate().getTime());
      enviados++;
    } else {
      console.error('Falhou (' + codigo + '): ' + m.getSubject() + ' -> ' + resp.getContentText().slice(0, 200));
      falhou = true;
      break;   // tenta de novo na proxima execucao, a partir deste e-mail
    }
  }
  // sem falha: a janela avanca ate o inicio desta execucao (a busca ainda volta 1h de folga)
  if (!falhou) maior = Math.max(maior, inicio - 60e3);
  props.setProperty('ULTIMO', String(maior));
  console.log(enviados + ' de ' + mensagens.length + ' e-mail(s) de Emprego enviado(s) para o garimpo.');
}

/** Cria (ou recria) o gatilho de 5 em 5 minutos. */
function instalar() {
  ScriptApp.getProjectTriggers().forEach(function (g) {
    if (g.getHandlerFunction() === 'verificarEmails') ScriptApp.deleteTrigger(g);
  });
  ScriptApp.newTrigger('verificarEmails').timeBased().everyMinutes(5).create();
  if (!GmailApp.getUserLabelByName(MARCADOR_MANUAL)) GmailApp.createLabel(MARCADOR_MANUAL);
  console.log('Pronto: verificarEmails roda a cada 5 minutos.');
}

/** Para tudo (remove o gatilho). */
function desinstalar() {
  ScriptApp.getProjectTriggers().forEach(function (g) {
    if (g.getHandlerFunction() === 'verificarEmails') ScriptApp.deleteTrigger(g);
  });
  console.log('Gatilho removido.');
}
