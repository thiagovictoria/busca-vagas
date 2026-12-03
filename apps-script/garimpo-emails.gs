/**
 * garimpo · respostas de recrutadores (Google Apps Script, roda na sua conta Google, sem custo).
 *
 * A cada 5 minutos procura no Gmail e-mails NOVOS com o marcador "garimpo" e envia cada um para a funcao
 * "email-resposta" do Supabase, que classifica (Cloudflare Workers AI) e manda a sugestao no Telegram.
 * So le e-mails com o marcador "garimpo" (crie um filtro no Gmail para aplica-lo sozinho).
 *
 * Configuracao (uma vez):
 *  1. Configuracoes do projeto (engrenagem) > Propriedades do script > adicionar:
 *       SEGREDO = o mesmo valor do secret EMAIL_SEGREDO do GitHub
 *  2. Selecione a funcao "instalar" e clique em Executar (autorize o acesso ao Gmail).
 *  3. Para testar na hora: selecione "verificarEmails" e Executar.
 */

const URL_FUNCAO = 'https://mjayohnvehotudjdmbwt.supabase.co/functions/v1/email-resposta';
const MARCADOR = 'garimpo';
const MAX_POR_VEZ = 30;          // e-mails por execucao
const DIAS_INICIAIS = 2;         // na primeira vez, olha so os ultimos 2 dias

function verificarEmails() {
  const props = PropertiesService.getScriptProperties();
  const segredo = props.getProperty('SEGREDO');
  if (!segredo) throw new Error('Falta a propriedade do script SEGREDO (veja o topo do arquivo).');

  const ultimo = Number(props.getProperty('ULTIMO') || 0);   // data (ms) do ultimo e-mail enviado com sucesso
  const desde = ultimo ? Math.floor(ultimo / 1000) - 3600 : Math.floor((Date.now() - DIAS_INICIAIS * 864e5) / 1000);
  const eu = (Session.getEffectiveUser().getEmail() || '').toLowerCase();

  const mensagens = [];
  GmailApp.search('label:' + MARCADOR + ' after:' + desde, 0, MAX_POR_VEZ).forEach(function (t) {
    t.getMessages().forEach(function (m) {
      const quando = m.getDate().getTime();
      const de = m.getFrom() || '';
      if (quando <= ultimo) return;                         // ja enviado
      if (eu && de.toLowerCase().indexOf(eu) >= 0) return;  // e-mail enviado por voce
      mensagens.push(m);
    });
  });
  mensagens.sort(function (a, b) { return a.getDate() - b.getDate(); });

  let maior = ultimo;
  for (let i = 0; i < mensagens.length; i++) {
    const m = mensagens[i];
    const resp = UrlFetchApp.fetch(URL_FUNCAO, {
      method: 'post',
      contentType: 'application/json',
      headers: { 'x-garimpo-segredo': segredo },
      payload: JSON.stringify({
        message_id: m.getId(),
        de: m.getFrom(),
        assunto: m.getSubject(),
        data: m.getDate().toISOString(),
        corpo: (m.getPlainBody() || '').slice(0, 8000),
      }),
      muteHttpExceptions: true,
    });
    const codigo = resp.getResponseCode();
    if (codigo >= 200 && codigo < 300) {
      maior = Math.max(maior, m.getDate().getTime());
    } else {
      console.error('Falhou (' + codigo + '): ' + m.getSubject() + ' -> ' + resp.getContentText().slice(0, 200));
      break;   // tenta de novo na proxima execucao, a partir deste e-mail
    }
  }
  props.setProperty('ULTIMO', String(maior));
  console.log(mensagens.length + ' e-mail(s) novo(s) com o marcador "' + MARCADOR + '".');
}

/** Cria (ou recria) o gatilho de 5 em 5 minutos. */
function instalar() {
  ScriptApp.getProjectTriggers().forEach(function (g) {
    if (g.getHandlerFunction() === 'verificarEmails') ScriptApp.deleteTrigger(g);
  });
  ScriptApp.newTrigger('verificarEmails').timeBased().everyMinutes(5).create();
  if (!GmailApp.getUserLabelByName(MARCADOR)) GmailApp.createLabel(MARCADOR);
  console.log('Pronto: verificarEmails roda a cada 5 minutos. Marcador "' + MARCADOR + '" existe no Gmail.');
}

/** Para tudo (remove o gatilho). */
function desinstalar() {
  ScriptApp.getProjectTriggers().forEach(function (g) {
    if (g.getHandlerFunction() === 'verificarEmails') ScriptApp.deleteTrigger(g);
  });
  console.log('Gatilho removido.');
}
