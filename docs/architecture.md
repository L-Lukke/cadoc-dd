# Arquitetura local

O fluxo local atende ao 8011 e ao 4010: motor declarativo, GUI, cadastro de regras adicionais, revisão local, SQLite, histórico e PDF. Fontes externas, conciliações entre competências e governança institucional continuam nos níveis seguintes. A cobertura está em [8011.md](8011.md) e [4010.md](4010.md).

## Fluxo

```text
GUI / CLI
  → lote e anexos locais
  → leitura segura e identificação dentro do escopo
  → XSD + pacote CADOC + pacote global
  → resultados por regra e cobertura por dimensão
  → geração do PDF a partir desses resultados
  → transação SQLite: XML + execução + resultados + achados + PDF
  → histórico, download e reexecução
```

Um lote pode conter vários CADOCs e anexos. Cada execução é atômica: falha no PDF ou na persistência não grava uma execução parcial. O lote e os anexos já enviados podem permanecer mesmo quando uma análise falha; outros arquivos do lote continuam independentes. Anexos são preservados, mas seu conteúdo não é avaliado no nível 1.

Na seleção automática, `codigoDocumento` determina o pacote inicial cadastrado em `rules/packages.json`. Um lote pode misturar 4010 e 8011. Uma seleção explícita fixa o pacote para todos os XMLs do lote; um documento incompatível recebe resultado de documento não suportado. Novas revisões exigem seleção explícita e não substituem automaticamente os pacotes iniciais.

## Módulos

| Módulo | Responsabilidade |
| --- | --- |
| `application/service.py` | Motor puro, estados, cobertura e identificação de escopo |
| `application/workflow.py` | Compor PDF, salvar execução e reproduzir entradas preservadas |
| `ingestion/xml_reader.py` | Leitura com limites, sem entidades externas/DTD/rede |
| `ingestion/periods.py` | Comparar competências AAAAMM ou AAAA-MM sem alterar o XML |
| `validation/xsd.py` | Compilar e validar pelo XSD local |
| `rule_engine/package.py` | Contrato, IDs/dependências, seletores, hashes e snapshots |
| `rule_engine/operators.py` | Operadores genéricos sem fórmulas regulatórias embutidas |
| `rule_engine/global_rules.py` | Contrato global e verificações sobre hashes e metadados |
| `rule_engine/catalog.py` | Rascunhos, regras adicionais, revisão e publicação local |
| `reporting/pdf.py` | PDF a partir do resultado, sem recalcular verificações |
| `persistence/store.py` | SQLite, migração, transações, consultas e artefatos |
| `scripts/preview.py` | Rotas HTTP locais e proteção de origem |

## Persistência

Banco: `data/db/cadoc_dd.sqlite3`, criado com a migração `database/migrations/001_initial.sql`. A versão do esquema é registrada em `PRAGMA user_version`. Chaves estrangeiras e transações são habilitadas; conexões por operação evitam compartilhar conexões entre threads. O banco usa WAL.

XMLs, auxiliares e PDFs são armazenados como BLOBs no SQLite. Isso permite confirmar ou desfazer arquivos e resultados juntos, sem referências a arquivos órfãos. `data/uploads`, `data/auxiliary` e `data/reports` não são destinos automáticos; podem ser usados para exportações explícitas.

| Tabela | Conteúdo |
| --- | --- |
| `batches` | Lote, nome e criação |
| `files` | Categoria, nome, tamanho, SHA-256 e bytes originais |
| `packages` | ID/versão únicos, hash, estado e snapshot completo |
| `runs` | Arquivo, pacote, instante, conclusão, JSON completo e vínculo de reexecução |
| `check_results` | Resultado de cada regra, inclusive sem achados e não avaliada |
| `findings` | Evidências detalhadas preservadas |
| `reports` | PDF, versão do template e SHA-256 |
| `drafts` | Conteúdo do rascunho, revisão otimista, origem e publicação |
| `reviews` | Revisor informado, justificativa e instante |
| `audit_events` | Registro de publicação e gravação de análises |

São mantidas até 100 evidências detalhadas por regra, com total de ocorrências e indicador de truncamento explícitos no JSON/PDF. Essa limitação não transforma resultados incompletos em aprovação.

## Regras globais

O [pacote global](global-rules.md) utiliza o contrato `rules/global.schema.json` e o mesmo cadastro versionado no SQLite. Os operadores verificam metadados por comparação ou expressão regular e recalculam hashes de bytes ou snapshots. As regras específicas dos CADOCs permanecem em pacotes separados.

A análise registra `global_package`, `provenance`, `execution_id` e totais por conjunto em `summaries`. Evidências positivas ficam em `observations`, dentro do resultado da regra; somente divergências são gravadas em `findings`.

## Regras e revisão

`pacote registrado → rascunho → validação de contrato → revisão local → versão revisada`

A GUI usa formulário para os metadados e parâmetros declarativos JSON por operador. O servidor valida contrato, seletores e dependências antes de salvar. Edição concorrente de um rascunho exige a revisão atual; alterações de outra sessão geram conflito.

Os pacotes do 8011 utilizam o contrato v2 (`rules/engine.schema.json`). O v3 (`rules/engine-v3.schema.json`) permite diferentes CADOCs e declara o formato de competência. O cadastro de uma versão derivada preserva o contrato e o catálogo de dimensões da origem.

As regras do pacote de origem ficam bloqueadas: não podem ser alteradas, removidas, ter tolerância aumentada ou severidade reduzida. Regras adicionais podem ser editadas no rascunho e são executadas cumulativamente. A revisão exige identificação do revisor, justificativa e confirmação explícita na interface. A versão publicada não pode ser reutilizada para outro conteúdo.

A revisão registra a identificação informada pelo operador local. Autenticação, segregação de funções e aprovação institucional estão previstas no nível 3. O registro local não equivale a validação pela autoridade regulatória.

Cadastros são dados externos ao código, registrados transacionalmente no SQLite e espelhados em JSON em `data/rules/`. Rascunhos exportados incluem a revisão. Versões exportadas incluem manifesto, regras e snapshot. Falha no espelhamento é informada, preservando o cadastro no banco. Edições manuais dos arquivos exportados não alteram os snapshots usados pelo histórico.

## Reprodução

Cada execução preserva os snapshots dos pacotes CADOC e global, incluindo regras, contratos, catálogo de dimensões e XSD do CADOC, além do contexto temporal e da versão do motor. A reexecução lê os bytes originais e esse snapshot, inclusive quando os arquivos atuais do projeto forem diferentes. Ela gera um novo registro vinculado à execução anterior, sem atualizar o antigo. Uma versão diferente do motor impede a opção de reprodução exata. As observações globais de ID, instante e canal correspondem à nova execução.

Downloads de XML e PDF verificam seu hash. Os hashes detectam alterações acidentais; não são assinaturas digitais nem substituem controles de acesso ao banco.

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

## PDF

O resultado da verificação e o impacto de uma falha são campos distintos. `passed` indica ausência de achados, `failed` indica inconsistência, `not_evaluated` indica verificação pendente e `error` indica falha técnica. A severidade `error` é apresentada como **Bloqueante** na coluna **Impacto se falhar**; ela não indica que a regra falhou.

O PDF contém lote/execução, CADOC/competência/leiaute identificado, versão e revisão do pacote, versão do motor/template, contexto temporal, cobertura das 12 dimensões, relação das verificações, achados, pendências, evidências, anexos e hashes. O resultado geral indica documentos não suportados e competências fora da cobertura. O PDF não equivale automaticamente a todos os relatórios exigidos pela regulamentação.

A geração usa [ReportLab/Platypus](https://www.reportlab.com/docs/reportlab-userguide.pdf); os testes extraem o texto com pypdf e o fluxo no navegador verifica o download.
