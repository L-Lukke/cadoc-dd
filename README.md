# CADOC DD

O CADOC DD é uma aplicação local de uso interno para validar arquivos CADOC em XML. A análise aplica regras versionadas, identifica inconsistências e registra verificações pendentes. Os resultados ficam disponíveis em PDF, JSON e no histórico local.

A aplicação organiza as avaliações pelas 12 dimensões de qualidade da RC 18/2025 e usa o DAMA-DMBOK como referência para a gestão dos dados. As regras ficam fora do código e têm versões próprias.

## Funcionalidades

A validação local atende ao **8011 (v01)** e ao **4010 (v1, a partir de janeiro de 2025)**. Funcionalidades disponíveis:

- Conferir a estrutura do XML pelo XSD e os formatos dos campos.
- No 8011, verificar esferas e CNPJs únicos, a equação de saldos, seis conciliações por esfera e a continuidade dos saldos entre competências (A001).
- No 4010, verificar cabeçalho, competência, tipo de remessa, códigos de conta únicos e formato dos saldos.
- Consultar os resultados por dimensão, severidade e estado, com a fonte e a evidência de cada verificação.
- Salvar arquivos, resultados e relatórios em um banco SQLite local.
- Consultar análises anteriores e executá-las novamente com as mesmas entradas e regras.
- Cadastrar regras adicionais, revisar rascunhos e publicar novas versões pela interface.

O 8011 reúne **31 regras: 26 locais, uma entre competências e quatro pendentes de fontes auxiliares**. O 4010 reúne **22 regras: 14 locais e 8 pendentes**. Cada análise também executa **6 regras globais** de integridade e rastreabilidade. O XML anterior do 8011 alimenta a A001; os demais documentos auxiliares são anexados sem avaliação de conteúdo. Consultas à Receita/CRD permanecem previstas no nível 2. Quando falta uma fonte necessária, a verificação fica pendente.

As documentações do [8011](docs/8011.md) e do [4010](docs/4010.md) detalham as regras e os critérios de interpretação das divergências entre fontes. No 4010, a política estrita exige contas de 10 dígitos e saldos sem sinal, com exatamente duas casas decimais; as conciliações COSIF dependem de fontes adicionais.

## Instalação e uso

Requisito: Python 3.10 ou superior. Na raiz do repositório, crie o ambiente e instale as dependências:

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

1. Selecione os XMLs. Cada cartão identifica o CADOC pelo conteúdo, mostra a competência e lista, em um aviso amarelo, os documentos necessários à análise.
2. Use os campos de cada cartão para enviar os documentos de apoio individualmente. No 8011, o campo **CADOC 8011 do mês anterior** aceita XML ou seleção pelo histórico. Os demais campos indicam **Revisão manual**; anexar um arquivo não aprova essas verificações.
3. Mantenha **Automática por CADOC** para usar os pacotes padrão, ou escolha uma versão específica. Selecione **Regras globais** e clique em **Iniciar análise**. Documentos faltantes não impedem a análise; as verificações correspondentes permanecem pendentes.
4. Confira as inconsistências e pendências. Use os filtros para localizar os resultados que precisa revisar.
5. Baixe o PDF, o JSON, o XML original ou o XML anterior utilizado. Esses arquivos também ficam disponíveis no **Histórico**.

Um lote pode misturar 4010 e 8011. Os campos de apoio pertencem ao XML do respectivo cartão, inclusive quando há mais de um 8011. **Outros anexos do lote** permite compartilhar documentos adicionais entre as análises. A identificação inicial não grava uma análise nem confirma a validade do conteúdo.

Abra a interface por esse endereço, em vez de abrir o HTML diretamente. Para usar outra porta, acrescente `--port 8766` ao comando. Para encerrar o servidor, pressione `Ctrl+C` no terminal.

### Histórico e armazenamento

O banco é criado automaticamente em `data/db/cadoc_dd.sqlite3` e guarda os XMLs, os auxiliares, os resultados e os PDFs. Recarregar a página limpa a seleção de arquivos, mas mantém as análises salvas.

A opção **Reexecutar mesma versão** recupera os XMLs atual e anterior, as regras, o XSD, o catálogo de dimensões e o contexto de competência da análise original. Ela cria uma nova execução vinculada à anterior, sem substituir o histórico nem buscar outro documento anterior. A ausência de um XML anterior também é preservada. Essa opção exige a mesma versão do motor usada na primeira análise.

Para guardar os dados em outra pasta, use `--data-dir /caminho/pasta`. Para fazer uma cópia do ambiente, encerre o servidor e copie a pasta de dados inteira.

O servidor aceita conexões apenas em `127.0.0.1`. O controle de acesso por usuário está previsto no nível 3.

## Regras globais

O [pacote global](docs/global-rules.md) verifica os hashes do arquivo e dos pacotes, as versões das regras e do motor, a origem do relatório e a identificação da execução. As regras se aplicam a todos os CADOCs e registram evidências também quando passam.

A origem do relatório é **CADOC DD**. O canal distingue interface, CLI, chamada ao motor e reexecução. O hash identifica os bytes analisados; as regras específicas continuam responsáveis pela validação do conteúdo.

A versão global pode ser selecionada na interface ou pela opção `--global-package` da CLI. No catálogo, selecione **Globais** para cadastrar regras adicionais em uma nova versão.

## Cadastro de regras

Os pacotes padrão estão em [rules/releases/8011/1.1.0](rules/releases/8011/1.1.0) e [rules/releases/4010/1.0.0](rules/releases/4010/1.0.0). O pacote original do 8011, versão `1.0.0`, permanece disponível. O arquivo [rules/packages.json](rules/packages.json) define os pacotes padrão por CADOC e a versão global. O arquivo `manifest.json` descreve a versão, as fontes e a cobertura do pacote. O `rules.json` define as verificações, os parâmetros, as tolerâncias e as dependências.

Para criar uma nova versão pela interface:

1. Em **Catálogo de regras**, escolha o pacote de origem, informe uma versão maior e clique em **Criar rascunho**.
2. Clique em **Nova regra adicional** e preencha os campos, incluindo operador, parâmetros JSON, dimensão, severidade e fonte.
3. Clique em **Salvar regra**. Regras adicionais podem ser editadas ou removidas enquanto o pacote estiver em rascunho.
4. Confira as regras e suas fontes, informe o revisor e a justificativa, confirme a revisão e publique.
5. Selecione a nova versão na próxima análise.

**Em divergências comparáveis, vale a regra mais estrita.** As regras herdadas do pacote de origem são preservadas; as novas restrições se somam às existentes. O motor valida o cadastro pelos contratos [v2](rules/engine.schema.json), [v3](rules/engine-v3.schema.json), [v4](rules/engine-v4.schema.json) e [global](rules/global.schema.json) e não executa código incluído nos arquivos de regras.

Cada análise guarda uma cópia das regras e referências dos pacotes CADOC e global utilizados. Uma versão registrada não pode ser substituída por outro conteúdo, e as análises anteriores permanecem como foram executadas.

O SQLite mantém o cadastro usado pelo programa. As pastas `data/rules/drafts/` e `data/rules/releases/<hash>/` recebem cópias JSON para consulta; editar essas cópias manualmente não altera o cadastro.

A revisão registra o nome informado pelo usuário local. Os pacotes iniciais têm estado `development`. A publicação de novas versões exige registro de revisão pelo responsável pelo reporte. Autenticação e separação entre quem cadastra e quem aprova estão previstas no nível 3.

## Uso pela linha de comando

Para analisar um arquivo:

```bash
.venv/bin/python scripts/analyze.py caminho/arquivo.xml
```

O código do documento é detectado no XML. Para testar o 4010, use `examples/4010/4010_valido_202609.xml`.

Para comparar as competências do 8011:

```bash
.venv/bin/python scripts/analyze.py examples/8011/8011_valido_202609.xml \
  --previous-xml examples/8011/8011_anterior_202608.xml
```

Sem essa opção, a análise busca no histórico um documento do mesmo remetente e do mês imediatamente anterior. Arquivos idênticos contam como uma única alternativa. Havendo conteúdos diferentes, a A001 fica pendente até a seleção explícita por `--previous-run ID` ou envio do XML. Use `--no-previous` para analisar sem essa busca.

A A001 usa tolerância zero e gera **alerta** nas diferenças de saldo. O PDF e o JSON registram valores, diferenças e identificação dos dois arquivos. Remetentes, competências, leiautes ou chaves incompatíveis deixam a regra pendente. Na interface, cada 8011 tem sua própria seleção de documento anterior; cada par passa pela conferência de compatibilidade.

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

O XML de exemplo do 8011 tem competência `201903`, anterior à cobertura indicada na planilha (`202104`). Por isso, ele retorna `outside_package_scope` e cinco pendências externas, embora passe no XSD e nas verificações de saldos e conciliações. Esse resultado se refere à cobertura do pacote disponível.

## Roadmap

### Nível 1 — Validação automática

**Disponível para 8011/v01 e 4010/v1.** Inclui seleção do XML, análise, armazenamento e geração de relatórios. O 4010 ainda depende de fontes auxiliares para conciliações contábeis COSIF e verificação da abrangência.

- Ler o XML e validar sua estrutura, seus campos e suas conciliações internas.
- Aplicar regras externas e versionadas, preservando a restrição mais estrita.
- Cadastrar regras adicionais e registrar a revisão local pela interface.
- Salvar documentos, regras utilizadas, resultados e evidências em SQLite.
- Gerar PDF e JSON e permitir a reexecução de análises anteriores.
- Testar documentos válidos, inconsistências e falhas de gravação.

### Nível 2 — Validação cruzada

**Parcialmente disponível: A001 do 8011.** Escopo: comparação do CADOC com outras fontes e competências.

- Ler bases auxiliares, identificando origem, versão, chaves, unidades e período.
- Comparar o mês atual com o anterior: A001 disponível por esfera e CNPJ, com entradas preservadas, parâmetros versionados e diferenças no PDF.
- Usar cadastros de CNPJs, remessas esperadas e outras fontes necessárias às regras.
- Configurar equivalências, tolerâncias e materialidade e apresentar as diferenças no PDF.
- Avaliar a extração de tabelas de documentos PDF.

Critério de conclusão: identificação de diferenças conhecidas e registro de fontes ausentes ou incompatíveis como pendências.

### Nível 3 — Governança

Escopo: responsabilidades, controles de acesso e acompanhamento das análises.

- Definir responsáveis pelos dados, revisores e aprovadores, com controle de acesso.
- Manter glossário, dicionário de dados e registro da origem e das transformações dos dados.
- Registrar quem propôs, aprovou e publicou cada mudança de regra.
- Acompanhar exceções, revisões humanas, planos de ação e resolução de inconsistências.
- Reunir evidências documentais e acompanhar a cobertura das dimensões e a reincidência dos problemas.
- Definir retenção, backup e restauração dos dados.

Critério de conclusão: rastreabilidade de cada avaliação e alteração de regra, incluindo responsáveis, aprovações, fontes e versões.

## Referências de qualidade

As dimensões de qualidade são acessibilidade, acurácia, adaptabilidade, clareza, comparabilidade, completude, confiabilidade, consistência, integridade, rastreabilidade, relevância e tempestividade. Elas estão no [catálogo de dimensões](rules/catalogs/dimensions.json), com referência ao art. 2º, § 2º, da [RC 18/2025 — Banco Central](https://www.bcb.gov.br/estabilidadefinanceira/exibenormativo?numero=18&tipo=Resolu%C3%A7%C3%A3o+Conjunta).

O [DAMA-DMBOK](https://dama.org/learning-resources/dama-data-management-body-of-knowledge-dmbok/) orienta a organização das regras de qualidade, dos metadados, das evidências e das responsabilidades previstas no roadmap. O catálogo interno define a associação entre regras, dimensões e áreas DAMA.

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
│   ├── engine.schema.json          # Contrato v2 do 8011
│   ├── engine-v3.schema.json        # Contrato para múltiplos CADOCs
│   ├── engine-v4.schema.json        # Contrato para comparação entre competências
│   ├── global.schema.json          # Contrato das regras globais
│   ├── packages.json               # Pacotes padrão por CADOC e global
│   ├── catalogs/                   # Dimensões e documentos de apoio por CADOC
│   └── releases/                   # Pacotes versionados por CADOC e globais
├── schemas/cadocs/                 # XSDs originais por CADOC e leiaute
├── examples/                      # XMLs para testar na interface
├── database/migrations/            # Estrutura do banco
├── templates/reports/              # Reservado para modelos de relatório
├── data/                           # Dados locais, fora do Git
│   ├── db/                         # Banco com documentos e resultados
│   └── rules/                      # Cópias JSON dos cadastros
├── docs/                           # Arquitetura, fontes e decisões sobre regras
└── tests/                          # Testes e arquivos de exemplo
```

Os detalhes dos componentes estão na [documentação de arquitetura](docs/architecture.md).

## Testes

Instale as dependências de desenvolvimento e execute:

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m unittest discover -s tests -v
```

Os testes verificam as regras do 8011 e do 4010, a leitura segura dos XMLs, o cadastro de regras, a gravação no banco, os relatórios e as rotas da interface. Incluem casos como diferenças de um centavo, duplicidades, datas inválidas e falhas de persistência.

Para testar também o fluxo no navegador, com banco temporário e regras fictícias:

```bash
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/browser_level1.py
.venv/bin/python tests/browser_cross_period.py
.venv/bin/python tests/browser_supporting_documents.py
```
