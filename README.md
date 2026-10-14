# CADOC DD

Aplicação local de uso interno para analisar CADOCs XML, identificar inconsistências e registrar evidências de qualidade. O projeto usa as 12 dimensões da RC 18/2025 como referência e as práticas de gestão de dados do DAMA-DMBOK. PDF, SQLite e governança fazem parte do objetivo final.

## Estado atual

O **nível 1 está implementado para o CADOC 8011, leiaute v01**: seleção, validação, banco local, histórico e PDF, pela interface ou pela linha de comando.

- 31 regras externas versionadas: 26 verificações locais e 5 dependentes de fontes auxiliares.
- Leitura segura do XML, validação pelo XSD fornecido, formatos, esferas e CNPJs únicos, equação de saldos e seis conciliações por esfera.
- Regras cumulativas: nas divergências comparáveis, aplica-se a restrição mais estrita.
- Resultados filtráveis por dimensão, severidade e estado, com fontes, evidências, versões e hashes.
- SQLite local com lotes, XMLs, auxiliares, execuções, regras, achados e PDFs.
- Relatório PDF e JSON, histórico após reinício e reexecução com o snapshot original.
- Cadastro de regras adicionais, edição de rascunhos, revisão e publicação de novas versões pela GUI.

**Fora do nível 1:** consulta à Receita/CRD, leitura e conciliação do conteúdo dos auxiliares, comparação com o mês anterior e governança institucional. O pacote original permanece identificado como desenvolvimento até que uma pessoa registre a revisão de uma nova versão. A entrega não simula revisão pelo responsável do reporte nem certificação regulatória.

As decisões, referências por célula e a cobertura estão em [docs/8011.md](docs/8011.md).

## Instalação

Requisito: Python 3.10 ou superior. Na raiz do projeto:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

No Windows, use `py` para criar o ambiente e `.venv\Scripts\python.exe` nos comandos seguintes. A instalação baixa as dependências; as análises são executadas sem acesso externo.

## Interface local

```bash
.venv/bin/python scripts/preview.py
```

Abra **http://127.0.0.1:8765**, selecione os XMLs, a versão de regras e clique em **Iniciar análise**. O resultado mostra achados e pendências, com filtros por dimensão, severidade e estado. **Baixar PDF**, **Baixar JSON** e **XML original** ficam disponíveis no resultado e no histórico.

Os auxiliares são anexados ao lote com nome, tamanho e hash, mas seu conteúdo ainda não é analisado. O banco é criado automaticamente em `data/db/cadoc_dd.sqlite3`. XMLs e PDFs ficam armazenados como BLOBs no próprio SQLite, na mesma transação dos resultados. Recarregar a página limpa a seleção; as análises salvas continuam no **Histórico**.

**Reexecutar mesma versão** usa o XML, as regras, o XSD, o catálogo e a competência corrente preservados. Gera uma nova execução vinculada à anterior. Os resultados das verificações são reproduzíveis; IDs, instantes e PDF da nova execução são próprios. Reexecução é recusada se a versão do motor mudou.

Para um ambiente separado, use `--data-dir /caminho/pasta`. A pasta contém o banco e as cópias JSON dos cadastros. Para copiar o ambiente manualmente, encerre o servidor e copie a pasta inteira. Autenticação e controles institucionais de acesso permanecem no nível 3.

O servidor escuta somente em `127.0.0.1`, exige origem local para a análise e serve apenas rotas explícitas. Para outra porta, use `--port 8766`. Para encerrar, pressione `Ctrl+C`. Abra a interface pelo servidor, não diretamente pelo HTML.

## Linha de comando

```bash
.venv/bin/python scripts/analyze.py caminho/arquivo.xml
```

Para fixar o contexto temporal e salvar o resultado:

```bash
.venv/bin/python scripts/analyze.py caminho/arquivo.xml \
  --current-period 202610 \
  --output data/reports/resultado-8011.json \
  --pdf data/reports/resultado-8011.pdf
```

Os destinos JSON e PDF devem ser novos; a CLI recusa sobrescrever arquivos. A análise e o PDF são sempre persistidos no banco, mesmo sem exportação para arquivos separados. Sem `--output`, o JSON é escrito na saída padrão. `--data-dir` seleciona o banco local. `--package` aceita um diretório de pacote; uma versão já registrada com outro conteúdo é recusada.

| Código de saída | Significado |
| --- | --- |
| 0 | Sem erros bloqueantes no escopo executado; verificar possíveis alertas no JSON |
| 1 | Inconsistências encontradas |
| 2 | Erro de entrada, configuração ou execução |
| 3 | Evidências pendentes, documento não suportado ou competência fora da cobertura |

A amostra fornecida usa `201903`, enquanto a planilha indica cobertura do leiaute a partir de `202104`. Ela passa no XSD e nas equações/conciliações, mas retorna `outside_package_scope`, além de cinco pendências externas. Isso não prova que o documento 8011 era inativo em 2019.

## Regras versionadas fora do código

O pacote executável está em [rules/releases/8011/1.0.0](rules/releases/8011/1.0.0). O `manifest.json` identifica a versão, a cobertura, as fontes e seus hashes; o `rules.json` contém verificações, campos, parâmetros, fórmulas, tolerâncias, severidades e dependências.

O [contrato do motor](rules/engine.schema.json) valida os parâmetros de cada operador. O carregador rejeita contratos inválidos, operadores desconhecidos, IDs repetidos, dependências ausentes e alterações do XSD que não correspondam ao hash declarado. O motor não executa código Python, JavaScript ou SQL proveniente de regras.

Cada resultado contém um snapshot autossuficiente: regras, contrato, XSD e catálogo de dimensões. O SQLite impede reutilizar o mesmo ID/versão com conteúdo diferente. As análises antigas não são reescritas. O pacote demonstrativo `rules/releases/0.1.0` permanece como histórico e não é executado.

### Cadastrar e revisar regras

1. Em **Catálogo de regras**, escolha o pacote de origem, informe uma versão maior e clique em **Criar rascunho**.
2. Selecione **Nova regra adicional**. Preencha ID, versão, descrição, dimensão, severidade, operador, parâmetros JSON, dependências, mensagem e fonte.
3. Clique em **Salvar regra**. O servidor valida o contrato, os seletores e as dependências. Regras adicionais do rascunho podem ser editadas ou removidas.
4. Confira o pacote completo e as fontes. Informe revisor e justificativa, confirme a revisão e publique.
5. Selecione a nova versão na tela de análise. O PDF identifica a versão e a revisão registrada.

Regras herdadas não podem ser afrouxadas, removidas ou reclassificadas. Restrições adicionais são cumulativas. Isso preserva a política de aplicar a condição mais estrita sem tentar inferir equivalência entre expressões arbitrárias. O controle de revisão usa o nome informado pelo operador local; autenticação e segregação de funções pertencem ao nível 3.

Os rascunhos são espelhados em `data/rules/drafts/`; versões revisadas, em `data/rules/releases/<hash>/`. O cadastro transacional e os snapshots registrados no SQLite são a referência para execução e histórico. Editar manualmente essas cópias exportadas não altera uma versão registrada. Falha de exportação JSON é informada sem perder o cadastro no banco.

Falta de fonte, pré-requisito inválido e erro técnico são estados explícitos. Nenhum deles é interpretado como aprovação. O mapeamento das regras às dimensões e áreas DAMA é uma classificação do projeto.

## Roadmap

### Nível 1 — Validação automática

**Implementado no escopo 8011/v01.**

- Leitura segura, identificação dentro do escopo, XSD e motor declarativo.
- Testes de fronteira, documentos inconsistentes e falhas de persistência.
- Cadastro de regras adicionais e revisão local pela GUI, preservando restrições herdadas.
- SQLite com lotes, documentos, execuções, snapshots, resultados e evidências.
- PDF e JSON com escopo, cobertura das dimensões, achados e limitações.
- Histórico e reexecução com as mesmas entradas e versões.

**Critério técnico atendido:** o 8011 percorre seleção, validação, persistência e PDF. Os testes exercitam também a publicação revisada de regras e a reprodução dos resultados. A revisão do conteúdo regulatório pelo responsável real do reporte é registrada quando essa pessoa operar o fluxo; não foi inventada pela aplicação.

### Nível 2 — Validação cruzada

- Ampliar as conciliações internas já disponíveis para documentos, fontes e competências diferentes.
- Importar bases auxiliares com origem, versão, chaves, unidades e período identificados.
- Implementar comparação entre mês atual e anterior, incluindo A001.
- Incorporar cadastro de CNPJs, remessas esperadas e demais fontes necessárias sem aprovação por ausência de evidência.
- Configurar equivalências, tolerâncias e materialidade nas regras; incluir reconciliações no PDF.
- Avaliar separadamente a extração de tabelas de PDF; anexar um documento não comprova seu conteúdo automaticamente.

**Critério de conclusão:** cruzamentos reproduzem diferenças conhecidas e identificam fontes ausentes ou incompatíveis, sem falsos resultados de aprovação.

### Nível 3 — Governança

- Definir responsáveis pelo dado, revisores e aprovadores.
- Manter glossário, dicionário de dados, metadados e linhagem.
- Implantar aprovação, publicação e substituição de regras com trilha de auditoria.
- Registrar exceções, revisão humana, planos de ação e resolução de achados.
- Organizar evidências documentais para dimensões que não dependem apenas do XML.
- Monitorar cobertura e reincidência; definir acesso, retenção, backup e restauração.

**Critério de conclusão:** cada avaliação e mudança de regra pode ser reconstruída com autoria, aprovação, fontes, evidências e versão.

## RC 18/2025 e DAMA

As 12 dimensões constam do [catálogo](rules/catalogs/dimensions.json): acessibilidade, acurácia, adaptabilidade, clareza, comparabilidade, completude, confiabilidade, consistência, integridade, rastreabilidade, relevância e tempestividade. A referência é o art. 2º, § 2º, da [RC 18/2025 — Banco Central](https://www.bcb.gov.br/estabilidadefinanceira/exibenormativo?numero=18&tipo=Resolu%C3%A7%C3%A3o+Conjunta).

O [DAMA-DMBOK](https://dama.org/learning-resources/dama-data-management-body-of-knowledge-dmbok/) orienta a gestão de dados. Sua aplicação no projeto inclui qualidade (regras e achados), governança (responsabilidades e aprovações), metadados (catálogo e linhagem), integração (conciliações), documentos (evidências), segurança (acesso e retenção) e operações (SQLite e backup).

O XML isolado não comprova todas as dimensões. Os resultados do motor devem ser avaliados junto ao escopo, às fontes disponíveis e aos controles da instituição.

## Estrutura

```text
cadoc-dd/
├── README.md
├── requirements.txt
├── ui/                              # Seleção, análise e apresentação dos resultados
├── scripts/
│   ├── preview.py                   # GUI, API local, histórico e cadastros
│   └── analyze.py                   # CLI de análise e exportação JSON
├── src/cadoc_dd/
│   ├── application/                 # Motor puro e workflow persistido
│   ├── ingestion/xml_reader.py      # Leitura XML segura
│   ├── validation/xsd.py            # XSD local
│   ├── rule_engine/
│   │   ├── package.py               # Contrato, dependências e snapshots
│   │   ├── catalog.py               # Rascunhos e revisão local
│   │   └── operators.py             # Operadores genéricos
│   ├── analysis/                    # Reservado à evolução das análises
│   ├── reporting/pdf.py             # PDF a partir do resultado
│   └── persistence/store.py         # SQLite, artefatos e transações
├── rules/
│   ├── engine.schema.json           # Contrato executável v2
│   ├── rule.schema.json             # Contrato demonstrativo original
│   ├── catalogs/dimensions.json
│   └── releases/
│       ├── 0.1.0/                   # Exemplo histórico não executável
│       └── 8011/1.0.0/              # Manifesto e regras do 8011
├── schemas/cadocs/8011/v01/          # XSD original fornecido
├── database/migrations/             # Migração inicial do banco
├── templates/reports/               # Reservado aos templates PDF
├── data/                            # Dados locais ignorados pelo Git
│   ├── db/                          # SQLite com XMLs e PDFs
│   └── rules/                       # Cópias JSON de rascunhos e versões
├── docs/
│   ├── architecture.md
│   ├── 8011.md                      # Cobertura e decisões sobre divergências
│   └── sources/8011/                # Planilha original e células extraídas
└── tests/
    ├── fixtures/8011/               # XML de exemplo original
    ├── test_engine_8011.py
    ├── test_http.py
    ├── test_level1.py               # Persistência, PDF e cadastro
    └── browser_level1.py            # Fluxo completo em Chromium
```

## Verificação

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
```

Teste opcional no navegador, com banco temporário e regras fictícias:

```bash
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser_level1.py
```

Os testes cobrem o exemplo recebido, diferenças de um centavo, seis totalizações, ajustes negativos, CNPJ numérico, duplicidades, datas, codificações, limite de tamanho, DTD/entidades, contratos inválidos e rotas HTTP. Os testes do handler HTTP usam requisições em memória, sem abrir uma porta.

A arquitetura e os limites das próximas camadas estão em [docs/architecture.md](docs/architecture.md).
