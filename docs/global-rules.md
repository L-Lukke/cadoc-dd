# Regras globais

O pacote `cadoc-global`, versão `1.0.0`, contém seis controles de integridade e rastreabilidade aplicáveis a todos os CADOCs. As regras são executadas junto ao pacote específico do documento, inclusive em análises de XML inválido ou documento não suportado.

## Cadastro e versões

- [Manifesto](../rules/releases/global/1.0.0/manifest.json): identificação, versão, estado e política de restrições.
- [Regras](../rules/releases/global/1.0.0/rules.json): operadores, parâmetros, dimensões, severidades e referências.
- [Contrato](../rules/global.schema.json): estrutura e parâmetros aceitos pelo motor.
- [Registro de pacotes](../rules/packages.json): versão global padrão no campo `global`.

Na interface, o campo **Regras globais** seleciona a versão aplicada ao lote. A versão global independe da seleção automática ou explícita do pacote CADOC. No catálogo, o pacote **Globais** permite criar rascunhos, acrescentar regras e publicar versões revisadas. As restrições herdadas permanecem obrigatórias.

A CLI aceita `--global-package caminho/do/pacote`. Sem essa opção, utiliza a versão definida no registro de pacotes.

```bash
.venv/bin/python scripts/analyze.py examples/4010/4010_valido_202609.xml \
  --global-package rules/releases/global/1.0.0 \
  --current-period 202610
```

## Controles

| ID | Dimensão | Verificação |
| --- | --- | --- |
| GLOBAL-ARQUIVO-HASH | Integridade | SHA-256 registrado corresponde aos bytes do arquivo analisado. |
| GLOBAL-PACOTE-HASH | Integridade | SHA-256 do pacote CADOC corresponde ao snapshot utilizado. |
| GLOBAL-REGRAS-GLOBAIS-HASH | Integridade | SHA-256 do pacote global corresponde ao snapshot utilizado. |
| GLOBAL-VERSOES | Rastreabilidade | IDs e versões dos pacotes correspondem aos manifestos; versão do motor está identificada. |
| GLOBAL-ORIGEM | Rastreabilidade | Origem do relatório é CADOC DD e o canal de execução está identificado. |
| GLOBAL-EXECUCAO | Rastreabilidade | Execução possui ID, instante UTC e nome de arquivo. |

Todas as regras iniciais têm impacto bloqueante em caso de inconsistência. Uma falha global participa da conclusão geral, independentemente do resultado das regras específicas do CADOC.

### Integridade do arquivo

O hash é calculado sobre os bytes originais, sem normalização ou conversão de codificação. O controle recalcula o SHA-256 e compara o resultado com `file.sha256`.

Esse controle identifica o conteúdo utilizado na análise. A autenticidade do emissor e a correção dos valores dependem de outras verificações. Mesmo um arquivo vazio ou um XML inválido tem um hash calculável; o resultado das regras de conteúdo permanece independente.

### Integridade dos pacotes

Os hashes dos pacotes usam a serialização JSON canônica dos snapshots: chaves ordenadas, UTF-8 e separadores sem espaços. Cada snapshot inclui manifesto, regras, contrato e catálogo de dimensões. O pacote CADOC também inclui o XSD.

### Versões das regras e do motor

Os IDs e versões apresentados no resultado devem corresponder aos manifestos dos snapshots. As versões seguem `MAJOR.MINOR.PATCH`. O resultado registra separadamente as versões de cada regra, de cada pacote e do motor.

### Origem do relatório

`provenance.report_origin` identifica **CADOC DD** como origem do relatório. `provenance.entry_point` registra o canal:

| Canal | Origem da execução |
| --- | --- |
| engine | Chamada direta ao motor ou ao fluxo de aplicação |
| gui | Interface HTTP local |
| cli | Linha de comando |
| replay | Reexecução pelo histórico |

Esses campos descrevem a produção do relatório. Não atribuem à plataforma a criação do XML nem identificam a instituição emissora.

### Identificação da execução

`execution_id` identifica a análise e corresponde ao ID da execução no banco. `executed_at` registra o instante em UTC. O nome do arquivo é armazenado em `file.name`. A reexecução recebe novo ID, novo instante e canal `replay`.

## Resultados e evidências

Cada resultado identifica seu conjunto em `scope`: `cadoc` ou `global`. `summary` contém os totais da análise; `summaries.cadoc` e `summaries.global` apresentam os totais separados.

As verificações globais registram comparações bem-sucedidas em `observations`. Divergências ficam em `evidence` e entram na contagem de ocorrências. Observações positivas não são gravadas como achados na tabela `findings`.

A cobertura das dimensões considera os dois conjuntos de regras. Os controles globais acrescentam evidências de integridade e rastreabilidade, com cobertura parcial dessas dimensões.

A interface permite filtrar pelo conjunto de regras. Para consultar os controles globais sem achados, selecione **Globais** e estado **Todos** ou **Sem achados**. O PDF inclui as versões, a origem do relatório e as evidências dos controles globais, inclusive quando as regras passam.

## Histórico e reexecução

Os dois pacotes são registrados no SQLite com restrição de unicidade por ID e versão. Alterar o conteúdo de uma versão registrada exige nova versão. O JSON da execução contém ambos os snapshots e hashes.

A reexecução recupera os pacotes da análise original, independentemente da versão padrão atual. Os resultados do CADOC e os estados dos controles globais permanecem reproduzíveis; as evidências de ID, instante e canal correspondem à nova execução. A reexecução exata exige a mesma versão do motor.
