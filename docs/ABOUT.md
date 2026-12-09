# Follow the Smart Money? What this project is

**Follow the Smart Money?** is a research website that tests one question: *if you copy what supposedly well-informed investors do, do you make money?*

It compares three groups:

1. **Company insiders.** Executives and directors buying or selling their own company's stock. They must report each trade to the SEC on Form 4, usually within two business days.
2. **Institutions and hedge funds.** Large investors must disclose their stock holdings every quarter on Form 13F, up to 45 days after the quarter ends.
3. **The crowd.** Public attention to each company, measured by daily Wikipedia page views.

## How it works

**Data collection.** The project downloads public data automatically: about 2.2 million insider trades, about 300,000 hedge-fund holdings reports, daily stock prices, and Wikipedia page views. It checks the data as it goes. For example, it confirms each ticker belongs to the right company, because tickers get reused after companies disappear.

**Research engine.** Raw data becomes "signals", such as *three insiders bought within a month* or *several hedge funds dumped this stock*. The engine then measures what each stock did afterwards. The key rule is that it only acts on information once it was actually public, so no backtest uses knowledge nobody had at the time. Every signal is also:

- compared with the same stocks on random dates,
- tested after adjusting for risk and trading costs,
- re-checked on 2019–2026 data that was not used to design it.

**Website.** A dark, terminal-style dashboard with:

- an executive overview of the findings,
- the **Smart Money Radar**: type any ticker (AAPL, GME, …) and see what all three groups are doing,
- a detailed research page for each group,
- the **Disagreement Engine**: what happens when the groups disagree,
- **Who Moves First?**: do prices, insiders, funds or the crowd move first,
- a scoreboard ranking every signal,
- a methodology page explaining exactly how everything was checked.

## What it found (2012–2026)

- **The fair test (strictest).** Each stock was compared with similar stocks (same size, value and momentum), luck was corrected for across all 23 ideas, and trading and short-selling costs were subtracted. **No idea reliably beats the market.**

- **Insider buying** contains real timing information about the insiders' own stock. After risk adjustment and trading costs, though, an outsider could not profit by copying it.
- **Insider selling looked telling, but it isn't.** Big CEO/CFO sales are followed by underperformance against the S&P 500, but not against similar stocks: bosses tend to sell after their stock has risen.
- **Copying hedge funds doesn't work.** Their filings arrive too late to act on, and stocks they dump together don't fall more than similar stocks.
- **Crowd attention doesn't predict prices.** Price moves come first, and attention follows.
- **When the groups agree,** you don't get a stronger signal.

## Why it's a strong portfolio piece

Its value isn't a money-making formula; most signals turned out not to be profitable. It shows the project can test a market claim the way professional researchers do:

- avoid hindsight (look-ahead) bias,
- verify the data,
- separate real effects from luck,
- report honestly when an idea doesn't work.

Finance interviewers tend to value that more than a backtest claiming huge returns.

## Limitations

- **Reddit and news data:** not used, because both were blocked from the environment the project was built in.
- **AI-written research summaries:** not included. They would need a paid Anthropic API key.
- **Wikipedia coverage:** about 77% of companies, because Wikipedia limited the download speed.
- **Storage:** the large raw data downloads (several GB) are **not** in the GitHub repository. The repo holds only the code and small result files, so viewing the project needs no large storage. Only rebuilding all the data from scratch does.
