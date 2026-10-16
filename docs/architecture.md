# Arquitetura local

O fluxo local atende ao 8011 e ao 4010: motor declarativo, GUI, cadastro de regras adicionais, revisão local, SQLite, histórico e PDF. A A001 do 8011 compara competências consecutivas. Outras conciliações, fontes externas e governança institucional continuam no roadmap. A cobertura está em [8011.md](8011.md) e [4010.md](4010.md).

## Fluxo

```text
GUI / CLI
  → lote e anexos locais
  → leitura segura e identificação dentro do escopo
  → seleção do XML anterior no histórico ou por envio explícito
  → XSD + pacote CADOC + pacote global
  → resultados por regra e cobertura por dimensão
  → geração do PDF a partir desses resultados
  → transação SQLite: XML atual + XML anterior + execução + resultados + achados + PDF
  → histórico, download e reexecução
```

Um lote pode conter vários CADOCs e anexos. Cada execução é atômica: falha no PDF ou na persistência não grava uma execução parcial. O lote e os anexos já enviados podem permanecer mesmo quando uma análise falha; outros arquivos do lote continuam independentes. Na interface, cada CADOC recebe sua própria seleção de anexos e de XML anterior. Documentos adicionais do lote podem ser compartilhados explicitamente. Anexos de revisão manual são preservados, mas seu conteúdo não é avaliado pelo motor.

Na seleção automática, `codigoDocumento` determina o pacote inicial cadastrado em `rules/packages.json`. Um lote pode misturar 4010 e 8011. Uma seleção explícita fixa o pacote para todos os XMLs do lote; um documento incompatível recebe resultado de documento não suportado. Novas revisões exigem seleção explícita e não substituem automaticamente os pacotes iniciais.

## Módulos

| Módulo | Responsabilidade |
| --- | --- |
| `application/service.py` | Motor puro, estados, cobertura e identificação de escopo |
| `application/workflow.py` | Compor PDF, salvar execução e reproduzir entradas preservadas |
| `application/references.py` | Selecionar documento anterior, deduplicar histórico e identificar ambiguidades |
| `application/supporting_documents.py` | Identificar o CADOC antes da análise e associar documentos de apoio por execução |
| `ingestion/xml_reader.py` | Leitura com limites, sem entidades externas/DTD/rede |
| `ingestion/periods.py` | Comparar competências AAAAMM ou AAAA-MM sem alterar o XML |
| `ingestion/reference.py` | Entrada do documento anterior e cálculo do mês precedente |
| `validation/xsd.py` | Compilar e validar pelo XSD local |
| `rule_engine/package.py` | Contrato, IDs/dependências, seletores, hashes e snapshots |
| `rule_engine/operators.py` | Operadores genéricos sem fórmulas regulatórias embutidas |
| `rule_engine/global_rules.py` | Contrato global e verificações sobre hashes e metadados |
| `rule_engine/catalog.py` | Rascunhos, regras adicionais, revisão e publicação local |
| `reporting/pdf.py` | PDF a partir do resultado, sem recalcular verificações |
| `persistence/store.py` | SQLite, migração, transações, consultas e artefatos |
| `scripts/preview.py` | Rotas HTTP locais e proteção de origem |

## Persistência

Banco: `data/db/cadoc_dd.sqlite3`, com migrações sequenciais em `database/migrations/`. A migração `002_run_references.sql` acrescenta os XMLs usados nas comparações, preservando as análises existentes. A versão do esquema é registrada em `PRAGMA user_version` (atual: 2). Chaves estrangeiras e transações são habilitadas; conexões por operação evitam compartilhar conexões entre threads. O banco usa WAL.

XMLs, auxiliares e PDFs são armazenados como BLOBs no SQLite. Isso permite confirmar ou desfazer arquivos e resultados juntos, sem referências a arquivos órfãos. `data/uploads`, `data/auxiliary` e `data/reports` não são destinos automáticos; podem ser usados para exportações explícitas.

| Tabela | Conteúdo |
| --- | --- |
| `batches` | Lote, nome e criação |
| `files` | Categoria, nome, tamanho, SHA-256 e bytes originais |
| `packages` | ID/versão únicos, hash, estado e snapshot completo |
| `runs` | Arquivo, pacote, instante, conclusão, JSON completo e vínculo de reexecução |
| `run_references` | Cópia imutável do XML anterior por execução, nome, tamanho e SHA-256 |
| `check_results` | Resultado de cada regra, inclusive sem achados e não avaliada |
| `findings` | Evidências detalhadas preservadas |
| `reports` | PDF, versão do template e SHA-256 |
| `drafts` | Conteúdo do rascunho, revisão otimista, origem e publicação |
| `reviews` | Revisor informado, justificativa e instante |
| `audit_events` | Registro de publicação e gravação de análises |

São mantidas até 100 evidências detalhadas por regra, com total de ocorrências e indicador de truncamento explícitos no JSON/PDF. Essa limitação não transforma resultados incompletos em aprovação.

Na A001, `comparisons` registra até 100 comparações, incluindo as que passaram; `comparison_count` preserva o total. `evidence` registra separadamente as divergências, inclusive as encontradas após a centésima comparação. `unmatched_keys` e `unmatched_count` registram as chaves incompatíveis com o mesmo limite de detalhamento. O resultado completo das verificações locais do anterior fica em `previous_document.checks`.

## Regras globais

O [pacote global](global-rules.md) utiliza o contrato `rules/global.schema.json` e o mesmo cadastro versionado no SQLite. Os operadores verificam metadados por comparação ou expressão regular e recalculam hashes de bytes ou snapshots. As regras específicas dos CADOCs permanecem em pacotes separados.

A análise registra `global_package`, `provenance`, `execution_id` e totais por conjunto em `summaries`. Evidências positivas ficam em `observations`, dentro do resultado da regra; somente divergências são gravadas em `findings`.

## Regras e revisão

Os campos de documentos de apoio estão no catálogo versionado `rules/catalogs/supporting-documents/1.0.0.json`, selecionado por `supporting_documents` em `rules/packages.json`. Cada campo identifica as regras que dependem da fonte, os formatos de upload, a finalidade e a eventual condição de aplicabilidade. A lista da interface considera o pacote selecionado; regras externas adicionais recebem um campo de revisão manual. A indicação de análise automática depende da presença do operador executável no pacote.

`POST /api/inspect` identifica o XML com o mesmo leitor seguro do motor, respeitando a codificação original. Retorna CADOC, competência, remetente, pacote e campos de apoio, sem persistir o arquivo ou executar a validação. XML inválido, documento não suportado ou pacote incompatível produzem mensagens específicas, sem atribuir documentos de outro CADOC.

As associações de anexos são validadas pelo servidor contra o lote, o pacote e os formatos permitidos. Nome do tipo de documento, regras associadas, versão e hash do catálogo ficam no JSON da execução. O PDF identifica os anexos pelo tipo e mantém o estado de não avaliados. Na reexecução, essas associações são preservadas.

`pacote registrado → rascunho → validação de contrato → revisão local → versão revisada`

A GUI usa formulário para os metadados e parâmetros declarativos JSON por operador. O servidor valida contrato, seletores e dependências antes de salvar. Edição concorrente de um rascunho exige a revisão atual; alterações de outra sessão geram conflito.

O 8011 versão `1.0.0` utiliza o contrato v2 (`rules/engine.schema.json`); o `1.1.0` utiliza o v4 (`rules/engine-v4.schema.json`), com o operador de comparação entre competências. O v3 (`rules/engine-v3.schema.json`) permite diferentes CADOCs e declara o formato de competência. Contratos anteriores permanecem inalterados. O cadastro de uma versão derivada preserva o contrato e o catálogo de dimensões da origem.

As regras do pacote de origem ficam bloqueadas: não podem ser alteradas, removidas, ter tolerância aumentada ou severidade reduzida. Regras adicionais podem ser editadas no rascunho e são executadas cumulativamente. A revisão exige identificação do revisor, justificativa e confirmação explícita na interface. A versão publicada não pode ser reutilizada para outro conteúdo.

A revisão registra a identificação informada pelo operador local. Autenticação, segregação de funções e aprovação institucional estão previstas no nível 3. O registro local não equivale a validação pela autoridade regulatória.

Cadastros são dados externos ao código, registrados transacionalmente no SQLite e espelhados em JSON em `data/rules/`. Rascunhos exportados incluem a revisão. Versões exportadas incluem manifesto, regras e snapshot. Falha no espelhamento é informada, preservando o cadastro no banco. Edições manuais dos arquivos exportados não alteram os snapshots usados pelo histórico.

## Reprodução

Cada execução preserva os snapshots dos pacotes CADOC e global, incluindo regras, contratos, catálogo de dimensões e XSD do CADOC, além do contexto temporal e da versão do motor. A reexecução lê os bytes originais e esse snapshot, inclusive quando os arquivos atuais do projeto forem diferentes. Ela gera um novo registro vinculado à execução anterior, sem atualizar o antigo. Uma versão diferente do motor impede a opção de reprodução exata. As observações globais de ID, instante e canal correspondem à nova execução.

O documento anterior selecionado é copiado para `run_references` na mesma transação dos resultados. A reexecução consulta essa cópia e confere seu hash com o resultado original; não refaz a busca automática no histórico. Seleções ausentes ou ambíguas também são preservadas. O motor atual é `1.3.0`; execuções de motores anteriores continuam disponíveis para consulta e download, mas não para reprodução exata nesta versão.

Downloads de XML atual, XML anterior e PDF verificam seu hash. Os hashes detectam alterações acidentais; não são assinaturas digitais nem substituem controles de acesso ao banco.

## API e limites

- Somente `127.0.0.1`, com lista de Hosts locais permitidos e validação de Origin/header específico nas mutações.
- Sem CORS aberto, listagem de diretórios ou serviço direto de `data/`.
- Até 25 MB por XML/auxiliar; 2 MB por requisição JSON de cadastro; timeout de leitura.
- Arquivos auxiliares nunca são executados. Nomes originais são metadados, não caminhos de gravação.
- XSDs e dependências usados na análise são locais. Documentos com DTD são recusados.
- Cálculos monetários usam `Decimal`; tolerâncias estão nas regras.
- Conteúdo de arquivos/regras é escapado no PDF e inserido como texto na GUI.
- Histórico é paginado; resultados e downloads usam identificadores gerados pelo sistema.

Para cópia manual do ambiente, encerre servidor/CLI e copie toda a pasta de dados. Backup automatizado, retenção, criptografia e perfis de acesso ainda pertencem à evolução de governança.

`POST /api/analyze` aceita uma origem de documento anterior: `X-Previous-File-ID` (XML anexado ao mesmo lote), `X-Previous-Run-ID` (execução escolhida) ou `X-Previous-Mode: none` (sem busca). Sem esses cabeçalhos, usa busca automática. O download do XML anterior preservado é `GET /api/runs/{id}/previous`. Pacotes sem operador de comparação não utilizam essa entrada.

`X-Attachment-IDs` contém uma lista JSON dos anexos da execução; `X-Supporting-Files` contém o objeto JSON `{tipo_de_documento: id_do_anexo}`. A GUI envia ambos em cada análise para separar os documentos dos CADOCs de um lote. O campo tipado `previous-xml` alimenta a A001 quando o pacote oferece esse operador. Sem seleção explícita de anexos, a API mantém a associação dos anexos do lote para compatibilidade com clientes anteriores.

## PDF

O resultado da verificação e o impacto de uma falha são campos distintos. `passed` indica ausência de achados, `failed` indica inconsistência, `not_evaluated` indica verificação pendente e `error` indica falha técnica. A severidade `error` é apresentada como **Bloqueante** na coluna **Impacto se falhar**; ela não indica que a regra falhou.

O PDF contém lote/execução, CADOC/competência/leiaute identificado, versão e revisão do pacote, versão do motor/template, contexto temporal, cobertura das 12 dimensões, relação das verificações, achados, pendências, evidências, anexos e hashes. O resultado geral indica documentos não suportados e competências fora da cobertura. O PDF não equivale automaticamente a todos os relatórios exigidos pela regulamentação.

A geração usa [ReportLab/Platypus](https://www.reportlab.com/docs/reportlab-userguide.pdf); os testes extraem o texto com pypdf e o fluxo no navegador verifica o download.
