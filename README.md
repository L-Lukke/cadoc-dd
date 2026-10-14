# CADOC DD

O CADOC DD é uma ferramenta de uso interno para conferir arquivos CADOC em XML. Você seleciona os arquivos, escolhe a versão das regras e recebe os resultados da análise, com as inconsistências encontradas e as verificações que ficaram pendentes. Os relatórios podem ser baixados em PDF e JSON, e as análises ficam salvas no histórico local.

O projeto organiza as avaliações pelas 12 dimensões de qualidade da RC 18/2025 e usa o DAMA-DMBOK como referência para a gestão dos dados. As regras ficam fora do código e têm versões próprias.

## O que já funciona

O **nível 1 está implementado para o CADOC 8011, leiaute v01**. Hoje, é possível:

- Conferir a estrutura do XML pelo XSD, os formatos dos campos, a unicidade de esferas e CNPJs, a equação de saldos e seis conciliações por esfera.
- Consultar os resultados por dimensão, severidade e estado, com a fonte e a evidência de cada verificação.
- Salvar arquivos, resultados e relatórios em um banco SQLite local.
- Consultar análises anteriores e executá-las novamente com as mesmas entradas e regras.
- Cadastrar regras adicionais, revisar rascunhos e publicar novas versões pela interface.

O pacote do 8011 reúne **31 regras: 26 locais e 5 que dependem de fontes auxiliares**. Os documentos auxiliares já podem ser anexados, mas seu conteúdo ainda não é analisado. Consultas à Receita/CRD e comparações com o mês anterior fazem parte das próximas etapas. Quando falta uma fonte necessária, a verificação fica pendente.

A [documentação do 8011](docs/8011.md) detalha as regras, as referências da planilha e as decisões tomadas quando as fontes divergem.

## Como usar

Você precisa de Python 3.10 ou superior. Na pasta do projeto, crie o ambiente e instale as dependências:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

No Windows, use `py` no lugar de `python3` e `.venv\Scripts\python.exe` nos comandos seguintes. A instalação precisa de internet; as análises funcionam localmente, sem consultas externas.

Inicie a interface:

```bash
.venv/bin/python scripts/preview.py
```

Abra **http://127.0.0.1:8765** no navegador:

1. Selecione os XMLs e, se necessário, anexe os documentos auxiliares.
2. Escolha a versão das regras e clique em **Iniciar análise**.
3. Confira as inconsistências e pendências. Use os filtros para localizar os resultados que precisa revisar.
4. Baixe o PDF, o JSON ou o XML original. Esses arquivos também ficam disponíveis no **Histórico**.

Abra a interface por esse endereço, em vez de abrir o HTML diretamente. Para usar outra porta, acrescente `--port 8766` ao comando. Para encerrar o servidor, pressione `Ctrl+C` no terminal.

### Histórico e armazenamento

O banco é criado automaticamente em `data/db/cadoc_dd.sqlite3` e guarda os XMLs, os auxiliares, os resultados e os PDFs. Recarregar a página limpa a seleção de arquivos, mas mantém as análises salvas.

A opção **Reexecutar mesma versão** recupera o XML, as regras, o XSD, o catálogo de dimensões e o contexto de competência da análise original. Ela cria uma nova execução vinculada à anterior, sem substituir o histórico. Essa opção exige a mesma versão do motor usada na primeira análise.

Para guardar os dados em outra pasta, use `--data-dir /caminho/pasta`. Para fazer uma cópia do ambiente, encerre o servidor e copie a pasta de dados inteira.

O servidor aceita conexões apenas em `127.0.0.1`. O controle de acesso por usuário está previsto no nível 3.

## Como cadastrar regras

As regras do 8011 estão em [rules/releases/8011/1.0.0](rules/releases/8011/1.0.0). O arquivo `manifest.json` descreve a versão, as fontes e a cobertura do pacote. O `rules.json` define as verificações, os parâmetros, as tolerâncias e as dependências.

Para criar uma nova versão pela interface:

1. Em **Catálogo de regras**, escolha o pacote de origem, informe uma versão maior e clique em **Criar rascunho**.
2. Clique em **Nova regra adicional** e preencha os campos, incluindo operador, parâmetros JSON, dimensão, severidade e fonte.
3. Clique em **Salvar regra**. Você pode editar ou remover as regras adicionais enquanto o pacote estiver em rascunho.
4. Confira as regras e suas fontes, informe o revisor e a justificativa, confirme a revisão e publique.
5. Selecione a nova versão na próxima análise.

**Em divergências comparáveis, vale a regra mais estrita.** As regras herdadas do pacote de origem são preservadas; as novas restrições se somam às existentes. O motor valida o cadastro pelo [contrato de regras](rules/engine.schema.json) e não executa código incluído nos arquivos de regras.

Cada análise guarda uma cópia das regras e referências utilizadas. Uma versão registrada não pode ser substituída por outro conteúdo, e as análises anteriores permanecem como foram executadas.

O SQLite mantém o cadastro usado pelo programa. As pastas `data/rules/drafts/` e `data/rules/releases/<hash>/` recebem cópias JSON para consulta; editar essas cópias manualmente não altera o cadastro.

A revisão registra o nome informado pelo usuário local. O pacote original continua marcado como desenvolvimento, e a revisão de uma nova versão deve ser feita pelo responsável pelo reporte. Autenticação e separação entre quem cadastra e quem aprova estão previstas no nível 3.

## Uso pela linha de comando

Para analisar um arquivo:

```bash
.venv/bin/python scripts/analyze.py caminho/arquivo.xml
```

Para informar a competência corrente usada nas verificações e exportar os relatórios:

```bash
.venv/bin/python scripts/analyze.py caminho/arquivo.xml \
  --current-period 202610 \
  --output data/reports/resultado-8011.json \
  --pdf data/reports/resultado-8011.pdf
```

Escolha nomes de saída que ainda não existam: o programa não sobrescreve arquivos. A análise e o PDF ficam salvos no banco mesmo sem exportação. Sem `--output`, o JSON aparece no terminal.

A opção `--data-dir` escolhe a pasta de dados, e `--package` permite indicar a pasta de um pacote de regras. O programa recusa um pacote cujo ID e versão já estejam cadastrados com outro conteúdo.

| Código de saída | Significado |
| --- | --- |
| 0 | Nenhum erro bloqueante nas verificações executadas; ainda pode haver alertas no JSON |
| 1 | Inconsistências encontradas |
| 2 | Erro de entrada, configuração ou execução |
| 3 | Evidência pendente, documento não suportado ou competência fora da cobertura |

O XML de exemplo tem competência `201903`, anterior à cobertura indicada na planilha (`202104`). Por isso, ele retorna `outside_package_scope` e cinco pendências externas, embora passe no XSD e nas verificações de saldos e conciliações. Esse resultado se refere à cobertura do pacote disponível.

## Roadmap

### Nível 1 — Validação automática

**Implementado para o 8011/v01.** O fluxo vai da seleção do XML ao relatório salvo no histórico.

- Ler o XML e validar sua estrutura, seus campos e suas conciliações internas.
- Aplicar regras externas e versionadas, preservando a restrição mais estrita.
- Cadastrar regras adicionais e registrar a revisão local pela interface.
- Salvar documentos, regras utilizadas, resultados e evidências em SQLite.
- Gerar PDF e JSON e permitir a reexecução de análises anteriores.
- Testar documentos válidos, inconsistências e falhas de gravação.

### Nível 2 — Validação cruzada

A próxima etapa é conferir o CADOC com outras fontes e competências.

- Ler bases auxiliares, identificando origem, versão, chaves, unidades e período.
- Comparar o mês atual com o anterior, incluindo a regra A001.
- Usar cadastros de CNPJs, remessas esperadas e outras fontes necessárias às regras.
- Configurar equivalências, tolerâncias e materialidade e apresentar as diferenças no PDF.
- Avaliar a extração de tabelas de documentos PDF.

Este nível estará concluído quando os cruzamentos identificarem diferenças conhecidas e apontarem fontes ausentes ou incompatíveis como pendências.

### Nível 3 — Governança

Esta etapa organiza as responsabilidades e o acompanhamento das análises.

- Definir responsáveis pelos dados, revisores e aprovadores, com controle de acesso.
- Manter glossário, dicionário de dados e registro da origem e das transformações dos dados.
- Registrar quem propôs, aprovou e publicou cada mudança de regra.
- Acompanhar exceções, revisões humanas, planos de ação e resolução de inconsistências.
- Reunir evidências documentais e acompanhar a cobertura das dimensões e a reincidência dos problemas.
- Definir retenção, backup e restauração dos dados.

Este nível estará concluído quando for possível reconstruir cada avaliação e mudança de regra, identificando responsáveis, aprovações, fontes e versões.

## Referências de qualidade

As dimensões usadas pelo projeto são acessibilidade, acurácia, adaptabilidade, clareza, comparabilidade, completude, confiabilidade, consistência, integridade, rastreabilidade, relevância e tempestividade. Elas estão no [catálogo de dimensões](rules/catalogs/dimensions.json), com referência ao art. 2º, § 2º, da [RC 18/2025 — Banco Central](https://www.bcb.gov.br/estabilidadefinanceira/exibenormativo?numero=18&tipo=Resolu%C3%A7%C3%A3o+Conjunta).

O [DAMA-DMBOK](https://dama.org/learning-resources/dama-data-management-body-of-knowledge-dmbok/) orienta a organização das regras de qualidade, dos metadados, das evidências e das responsabilidades previstas no roadmap. A associação entre regras, dimensões e áreas DAMA é uma classificação do projeto.

As verificações automáticas apoiam a revisão do reporte. A avaliação completa também depende das fontes disponíveis, das evidências documentais e dos controles da instituição.

## Estrutura do projeto

```text
cadoc-dd/
├── README.md
├── requirements.txt                # Dependências para executar o programa
├── requirements-dev.txt            # Dependências para os testes
├── ui/                             # Interface no navegador
├── scripts/
│   ├── preview.py                  # Servidor local e API
│   └── analyze.py                  # Análise pela linha de comando
├── src/cadoc_dd/
│   ├── application/                # Coordenação das análises
│   ├── ingestion/                  # Leitura dos XMLs
│   ├── validation/                 # Validação por XSD
│   ├── rule_engine/                # Execução e cadastro das regras
│   ├── analysis/                   # Reservado para novas análises
│   ├── reporting/                  # Geração de PDF
│   └── persistence/                # Armazenamento em SQLite
├── rules/
│   ├── engine.schema.json          # Formato aceito pelo motor de regras
│   ├── catalogs/                   # Catálogo de dimensões
│   └── releases/8011/1.0.0/         # Pacote inicial do 8011
├── schemas/cadocs/8011/v01/         # XSD fornecido
├── database/migrations/            # Estrutura do banco
├── templates/reports/              # Reservado para modelos de relatório
├── data/                           # Dados locais, fora do Git
│   ├── db/                         # Banco com documentos e resultados
│   └── rules/                      # Cópias JSON dos cadastros
├── docs/                           # Arquitetura, fontes e decisões sobre regras
└── tests/                          # Testes e arquivos de exemplo
```

Os detalhes dos componentes estão na [documentação de arquitetura](docs/architecture.md).

## Como rodar os testes

Instale as dependências de desenvolvimento e execute:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
```

Os testes verificam as regras do 8011, a leitura segura dos XMLs, o cadastro de regras, a gravação no banco, os relatórios e as rotas da interface. Incluem casos como diferenças de um centavo, duplicidades, datas inválidas e falhas de persistência.

Para testar também o fluxo no navegador, com banco temporário e regras fictícias:

```bash
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser_level1.py
```
