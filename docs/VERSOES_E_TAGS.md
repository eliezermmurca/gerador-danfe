# Versões e tags

Tags anotadas sugeridas para o repositório (uma por versão publicada). Datas conforme o CHANGELOG.

| Tag | Data | Resumo |
|---|---|---|
| v1.0 | 2026-10-23 | Gerador em lote (chaves e carga), tela e instalador |
| v1.1 | 2026-12-11 | Leiaute NT 2026.010 (IBS/CBS/IS), CRT, coluna QTDE CX |
| v1.2 | 2026-12-11 | Protocolo lido do banco, status SEFAZ-SP, boletos intercalados |
| v1.2.1 | 2026-12-11 | infAdFisco em Informações Complementares, IS/IPI por item, margem 4 mm, cBenef |
| v1.2.2 | 2026-12-11 | Auditoria pelo Manual do DANFE (fonte, tamanhos mínimos, NCM, continuação) |
| v1.3 | 2026-12-11 | Impressão por NF e por data de entrega; título sem código de barras = Pix/depósito |

A data da v1.1 é a do pacote do instalador (o código da v1.1 foi concluído entre 07/12 e 11/12/2026).

Exemplo, no repositório, com o commit de cada versão:

```
git tag -a v1.3 -m "Gerador de DANFE v1.3" <commit>
git push origin --tags
```
