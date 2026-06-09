# aiqfome-scraper

Scraper de cardápios de pizzarias no aiqfome para Pato Branco - PR.

Navega pela listagem da cidade, filtra só os restaurantes relevantes (pizza, calzone), entra em cada um e extrai o cardápio completo com preços por tamanho, descrições e combos. Resultado salvo em JSON.

---

## Estrutura do projeto

```
aiqfome-scraper/
├── scraper.py        # script principal
├── README.md
└── results/          # criada automaticamente na primeira execução
    └── aiqfome_patobranco_YYYYMMDD_HHMM.json
```

---

## Instalação

Precisa de Python 3.10+ e do Playwright com o browser Chromium.

```bash
pip install playwright beautifulsoup4 lxml
playwright install chromium
```

---

## Como usar

```bash
# Roda tudo — todos os restaurantes filtrados
python3 scraper.py

# Testa com os primeiros N restaurantes (útil para desenvolvimento)
python3 scraper.py 5
```

O JSON é salvo automaticamente em `results/` com timestamp no nome.

---

## O que o scraper faz, passo a passo

1. Abre `aiqfome.com/PR/pato-branco` (que redireciona para a listagem da cidade)
2. Faz scroll progressivo até carregar todos os cards de restaurantes
3. Lê as categorias de cada card (`Pizza`, `Hamburger`, `Açaí`...) e filtra — só avança quem tiver ao menos uma categoria de `CATEGORIAS_ALVO`
4. Para cada restaurante incluído, abre a página do cardápio e extrai:
   - Seções (ex: _Pizzas_, _Pizza Broto ou Pequena_)
   - Itens com nome, descrição e preços por tamanho
   - Combos em seção separada
5. Salva tudo em JSON, incluindo a lista de restaurantes excluídos para auditoria

---

## Configuração

As principais variáveis ficam no topo do `scraper.py`:

**`CATEGORIAS_ALVO`** — quais categorias do card incluem um restaurante. Funciona por substring, sem acento, sem diferenciar maiúsculas. Vazio inclui todos.

```python
CATEGORIAS_ALVO = ["pizza", "calzone"]
```

**`IGNORAR_SECOES`** — palavras que identificam seções do cardápio a descartar dentro de cada restaurante (bebidas, hambúrgueres, açaí...). Também por substring normalizada, então `"paste"` cobre _pastel_, _pasteis_ e _pastéis_.

```python
IGNORAR_SECOES = [
    "bebida", "refrigerante", "hamburguer", "burger",
    "paste", "esfiha", "acai", "sorvete", ...
]
```

Seções de **combo** nunca são ignoradas pelo `IGNORAR_SECOES`, mesmo que tenham palavras como "refrigerante" no nome (ex: _Combo Big + Broto + Refrigerante_).

---

## Estrutura do JSON de saída

```json
{
  "metadata": {
    "cidade": "Pato Branco - PR",
    "fonte": "https://aiqfome.com/PR/pato-branco",
    "data_coleta": "2026-03-11T21:00:00",
    "total_incluidos": 56,
    "total_excluidos": 312,
    "filtro_categorias_alvo": ["pizza", "calzone"]
  },
  "restaurantes": [
    {
      "nome": "Big Pizza",
      "url": "https://aiqfome.com/PR/pato-branco/big-pizza",
      "categorias_card": "Pizza, Combo com Coca-Cola",
      "categorias": [
        {
          "categoria": "Pizzas",
          "tamanhos_disponiveis": ["Média (10 Fatias)", "Grande (12 Fatias)", "..."],
          "itens": [
            {
              "nome": "Recheada",
              "descricao": "Mussarela, milho, ervilha, palmito...",
              "precos_por_tamanho": {
                "Média (10 Fatias)":  { "preco": "R$ 85,00", "preco_original": null },
                "Grande (12 Fatias)": { "preco": "R$ 72,00", "preco_original": "R$ 90,00" }
              }
            }
          ]
        }
      ],
      "combos": [
        {
          "categoria": "Pizza Família - Combo",
          "tamanhos_disponiveis": ["Grande + Broto doce", "Gigante + Broto doce"],
          "itens": [ ... ]
        }
      ]
    }
  ],
  "excluidos": [
    { "nome": "Perottoni Food Truck", "url": "...", "categorias_card": "Hamburger, Porções, Lanche" },
    { "nome": "MB Hamburgueria",      "url": "...", "categorias_card": "Hamburger, Lanche, Porções" }
  ]
}
```

A chave `excluidos` lista todos os restaurantes descartados na etapa de filtragem da listagem, com a categoria que levou à exclusão. Útil para verificar se algum restaurante relevante foi excluído por engano.

---

## Interface TypeScript

Tipagem completa do JSON de saída para uso em sistemas que consomem ou analisam os dados.

```typescript
interface AiqfomeResult {
  metadata: Metadata;
  restaurantes: Restaurante[];
  excluidos: RestauranteExcluido[];
}

interface Metadata {
  cidade: string;                      // ex: "Pato Branco - PR"
  fonte: string;                       // URL da listagem
  data_coleta: string;                 // ISO 8601, ex: "2026-03-11T08:04:55.077879"
  total_incluidos: number;
  total_excluidos: number;
  filtro_categorias_alvo: string[];    // ex: ["pizza", "calzone"]
}

interface Restaurante {
  nome: string;
  url: string;
  categorias_card: string;             // categorias anunciadas na listagem, ex: "Pizza, Calzone"
  categorias: Secao[];                 // seções do cardápio (exceto combos)
  combos: Secao[];                     // seções identificadas como combo
  erro?: string;                       // presente apenas quando o scraping da página falhou
}

interface Secao {
  categoria: string;                   // nome da seção, ex: "Pizzas", "Pizza Broto"
  tamanhos_disponiveis: string[];      // ex: ["Broto (6 fatias)", "Grande (12 fatias)"]
  itens: Item[];
  horario?: string;                    // ex: "18:00 - 23:30", presente só quando informado
}

interface Item {
  nome: string;                        // sabor ou nome do produto
  descricao: string | null;            // ingredientes/descrição, null quando ausente
  precos_por_tamanho: Record<string, Preco>; // chave = tamanho (mesmo valor de tamanhos_disponiveis)
}

interface Preco {
  preco: string;                       // preço atual, ex: "R$ 72,00"
  preco_original: string | null;       // preço antes do desconto, null se não há promoção
}

interface RestauranteExcluido {
  nome: string;
  url: string;
  categorias_card: string;             // categorias que levaram à exclusão
}
```

---

## Diagnóstico

Se o scraper rodar e não encontrar nenhum restaurante, ele salva automaticamente o HTML da página de listagem em `debug_listagem.html` na pasta do script. Abra esse arquivo no browser e inspecione os links — provavelmente o site mudou a estrutura dos cards ou a URL da cidade.

---

## Prompt para análise com IA

Use o prompt abaixo ao carregar um arquivo JSON gerado pelo scraper em uma ferramenta de IA (ChatGPT, Claude, etc.). Ele fornece o contexto necessário para que a IA entenda a estrutura e responda perguntas úteis sobre os dados.

---

```
Você recebeu um arquivo JSON com cardápios de pizzarias de Pato Branco - PR,
coletados do site aiqfome.com.

## Estrutura do JSON

- `metadata` — informações da coleta: cidade, data, total de restaurantes
  incluídos e excluídos, e quais categorias foram usadas como filtro.

- `restaurantes` — array com os restaurantes que passaram no filtro.
  Cada restaurante tem:
  - `nome` e `url` — nome e link da página no aiqfome
  - `categorias_card` — categorias que o restaurante anuncia na listagem
    (ex: "Pizza, Calzone, Combo")
  - `categorias` — array de seções do cardápio (ex: Pizzas, Pizza Broto).
    Cada seção tem:
    - `categoria` — nome da seção
    - `tamanhos_disponiveis` — lista dos tamanhos oferecidos nessa seção
      (ex: ["Broto (6 fatias)", "Média (8 fatias)", "Grande (12 fatias)"])
    - `horario` — horário de disponibilidade da seção, quando informado
    - `itens` — lista de pizzas/produtos. Cada item tem:
      - `nome` — sabor ou nome do produto
      - `descricao` — ingredientes ou descrição, quando disponível
      - `precos_por_tamanho` — objeto onde cada chave é um tamanho e o
        valor tem `preco` (preço atual) e `preco_original` (preço antes
        do desconto, ou null se não há promoção)
  - `combos` — mesma estrutura de `categorias`, mas para seções de combo
    (ex: "Combo Família", "Combo Big + Broto + Refrigerante"). Os tamanhos
    aqui costumam descrever o conteúdo do combo completo.

- `excluidos` — restaurantes que existem na listagem mas foram descartados
  por não anunciarem as categorias-alvo (pizza/calzone). Cada entrada tem
  `nome`, `url` e `categorias_card`. Útil para auditar o filtro.

## O que você pode fazer com esses dados

### Análise de mercado e preferências da população
- Quais sabores aparecem em mais restaurantes — o que a população já espera encontrar
- Quais ingredientes dominam as descrições — preferências reais por cobertura
- Sabores raros ou ausentes no mercado — oportunidades de diferenciação
- Quais tamanhos são mais oferecidos — o que a cidade está acostumada a pedir

### Inteligência competitiva para uma pizzaria
- Comparar o preço de um mesmo tamanho entre todos os concorrentes
- Identificar gaps de precificação — faixas de preço que ninguém ocupa
- Ver quem pratica promoções frequentes vs quem mantém preço firme
- Analisar como os concorrentes estruturam combos e qual lógica de bundle usam
- Identificar restaurantes especializados em pizza vs generalistas (pizza + lanche + açaí)
  — e como isso afeta o posicionamento percebido
- Detectar tamanhos ausentes no mercado que poderiam ser um diferencial
  (ex: ninguém oferece um tamanho entre broto e média)

### Decisões de cardápio
- Quais sabores todo mundo tem — commodities onde é difícil se destacar
- Quais combos os concorrentes oferecem e como precificam o bundle vs individual
- Quais descrições de ingredientes são mais detalhadas — restaurantes que apostam
  em comunicar qualidade vs os que só listam o sabor

### Auditoria do filtro
- Verificar os restaurantes excluídos e confirmar que nenhuma pizzaria relevante
  ficou de fora por ter anunciado uma categoria inesperada

Responda em português. Quando citar preços, mantenha o formato original
"R$ X,XX". Quando não encontrar uma informação no JSON, diga claramente
que ela não está disponível nos dados.
```
