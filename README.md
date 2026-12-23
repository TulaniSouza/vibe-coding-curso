# Saboaria Artesanal

Aplicativo em Streamlit com um catálogo público para clientes e um painel privado
para a administração. O catálogo mostra a quantidade disponível para limitar o carrinho,
mas não mostra pedidos nem informações financeiras. O visual usa um tema claro botânico consistente e se adapta a
computadores, tablets e celulares.

## Preparar o ambiente

Requer Python 3.9 ou mais recente.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python setup_admin.py
```

O último comando pede uma senha administrativa e grava somente um hash com salt
em `.streamlit/admin_credentials.json`. A senha em texto não é gravada. No
Windows, ative o ambiente com `.venv\Scripts\activate`.
O teclado permite espaços, cedilhas, acentos e caracteres especiais na senha.
Use pelo menos 12 caracteres e uma frase longa, difícil de adivinhar.

### Notificação por e-mail

Sem configurar um servidor SMTP, o sistema não consegue enviar e-mail. Configure
as variáveis de ambiente `SMTP_HOST`, `SMTP_PORT`, `SMTP_FROM`,
`SMTP_USER` e `SMTP_PASSWORD` antes de iniciar a aplicação. `SMTP_STARTTLS`
aceita `1` por padrão. As tentativas ficam registradas na aba **Clientes** do
painel administrativo. SMS/WhatsApp automático exige credenciais de um provedor
de mensagens e não é feito pelo sistema sem essa integração.

## Iniciar os aplicativos

Abra dois terminais, ative o ambiente nos dois e inicie primeiro o painel
administrativo. Entre com a senha para inicializar os dados e publicar a vitrine:

```bash
streamlit run admin.py --server.address 127.0.0.1 --server.port 8502
```

Depois, inicie o catálogo público no outro terminal:

```bash
streamlit run app.py --server.address 127.0.0.1 --server.port 8501
```

O catálogo fica em `http://127.0.0.1:8501`; o painel administrativo, em
`http://127.0.0.1:8502`. Mantenha o painel administrativo ligado somente ao
computador local. Não encaminhe nem publique a porta 8502. O painel exige senha,
limita tentativas por sessão e pede novo login na próxima interação após
15 minutos sem atividade.

### Publicação no GitHub Codespaces

Se o navegador mostrar **HTTP 401** ao abrir uma porta encaminhada, a porta está
privada e exige autenticação do Codespaces. Para publicar somente a vitrine:

1. Abra o painel **PORTS** do VS Code.
2. Na porta `8501`, escolha **Port Visibility > Public**.
3. Mantenha a porta `8502` como **Private**.

Você pode confirmar e trocar a visibilidade pela linha de comando:

```bash
gh codespace ports visibility 8501:public
gh codespace ports visibility 8502:private
```

Não coloque o painel administrativo em modo público. Um HTTP 401 na porta
administrativa é um comportamento esperado de proteção; o acesso correto é pelo
Codespaces com o usuário autorizado ou por VPN/túnel seguro.

## O que o painel permite

- **Produtos:** cadastrar, editar e arquivar produtos; arquivar remove do catálogo
  público, mas preserva o histórico de pedidos.
- **Peso:** cadastrar o peso do produto em gramas em campo próprio. O peso é
  publicado no catálogo e não precisa ser repetido na descrição.
- **Estoque:** consultar quantidades e registrar entradas/saídas com motivo.
- **Pedidos:** registrar pedidos, reservar o estoque, acompanhar a separação e
  cancelar. O cancelamento devolve os itens ao estoque; pedidos enviados não podem
  ser cancelados pelo painel. Pedidos feitos na vitrine aparecem automaticamente
  nesta aba e incluem nome, contato, endereço e observações do cliente.
- **Financeiro:** registrar entradas e saídas e consultar resultados por dia,
  semana, mês ou ano. Os
  lançamentos são manuais, inclusive as entradas de pedidos pagos; o painel
  apresenta gráficos mensais, resumo anual e detalhamento por categoria e
  lançamento. O resultado exibido é entradas menos saídas registradas e não
  substitui contabilidade nem integração de pagamentos.

Na aba **Ver vitrine** do painel, a administradora pode conferir o catálogo
exatamente como os clientes o veem. As alterações de produtos são publicadas
automaticamente; o botão de sincronização é apenas uma opção de recuperação.

As descrições de produtos preservam as quebras de linha no catálogo.

## Fotos e dados

O banco administrativo fica em `data/private/admin.db`. A vitrine usa uma cópia
separada, `data/public/catalogo.db`, com
somente nome, ingredientes, descrição, preço, categoria, quantidade disponível
e fotos de produtos ativos; essa cópia não possui pedidos nem dados financeiros.
Fotos públicas ficam em
`data/public/images/`. Esses dados estão em `data/`, que não é incluída no Git.
São aceitas até cinco fotos JPEG, PNG ou WEBP por produto, limitadas a 5 MB e
20 milhões de pixels cada. O conteúdo é validado, regravado sem metadados
originais e salvo com nome aleatório. Faça backup de toda a pasta `data/`.

Esta configuração foi preparada para uso local. Se o catálogo for publicado na
internet, a instalação pública precisa de `app.py`, `catalog_db.py`,
`photo_storage.py`, `requirements.txt` e `data/public/`. Não copie
`data/private/` nem disponibilize `database.py`, `admin.py`, `admin_auth.py` ou
`setup_admin.py` nessa instalação. Mantenha a porta 8502 fora do alcance público.
Se os apps estiverem em servidores diferentes, será preciso sincronizar
`data/public/` por um processo privado; não compartilhe o banco administrativo.
Para administrar remotamente, use VPN ou túnel seguro. Antes de uma publicação
multiusuário, configure também HTTPS, autenticação no proxy ou provedor de
identidade, controle de acesso e backups testados. Uma senha no app sozinha não
torna uma instalação pública segura.

## Tema e responsividade

O tema claro está definido em `.streamlit/config.toml`, com cores de texto e
fundo de contraste alto. A aplicação aplica as mesmas cores às duas telas para
evitar títulos escuros sobre fundo escuro. Em tablets, as colunas reorganizam-se
em duas; em telas pequenas, passam para uma coluna e as abas podem ser roladas
horizontalmente. O menu superior de configuração do Streamlit fica oculto na
interface para não expor uma alternância de tema que conflite com a identidade
visual fixa.

## Testes

```bash
python -m unittest discover -s tests
```
