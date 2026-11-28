# Owner claims: labelling sheet (for Milestone 4)

These claims test whether the engine's confidence numbers can be trusted. When the engine says
"80% confident", it should be right about 80% of the time. To check that, it needs claims where
**you** have decided the right answer beforehand.

## How to label

After each **Label:**, write one of these words:

| Label | Use it when |
|---|---|
| `true` | The evidence clearly says yes. |
| `false` | The evidence clearly says no. |
| `contested` | Experts who have studied it genuinely disagree in the research. If only the public argues about it, that doesn't count. |
| `skip` | The claim is too vague, or it depends on how a word is defined, so it has no single answer. |

- **Decide from your own knowledge, plus a quick check** of a source you trust: Wikipedia, a
  government or WHO page, or a review article.
- **Don't ask ChatGPT, Claude or another AI.** The system under test is an AI, so AI-made labels
  would only test it against itself.
- **Note:** is optional. Write one line on why, or which source you used. It helps when the engine
  disagrees with you later.
- You may reword an unclear claim before labelling it. Say so in the note.
- Fifty usable labels from Parts A and B are enough, so skip freely.

---

## Part A: claims from the 10 sample decompositions

### Q: Is flying more dangerous than driving?

**A01.** Commercial airline travel has a higher risk of death per passenger-distance travelled than passenger-car travel.
Label: false
Note: Commercial airlines are way safer than driving a car

**A02.** Commercial airline travel has a higher risk of death per passenger journey than passenger-car travel.
Label: contested
Note: Need to also consider the frequency of which people drive vs fly

**A03.** Travel in private aircraft has a higher risk of death per passenger-distance travelled than passenger-car travel.
Label: true
Note: The main exception is general aviation (private or small planes), which carries a higher risk than driving

### Q: Is the Great Wall of China visible from space?

**A04.** The Great Wall of China is visible to the unaided eye from low Earth orbit under favorable viewing conditions.
Label: false
Note:

**A05.** The Great Wall of China is visible using optical instruments from low Earth orbit.
Label: true
Note: Only in good viewing conditions with high-powered camera lenses

**A06.** The Great Wall of China is visible to the unaided eye from the Moon.
Label: false
Note:

### Q: Do tariffs protect domestic jobs?

**A07.** Tariffs increase total domestic employment compared with no tariffs.
Label: contested
Note:

**A08.** Tariffs increase employment in domestic industries competing with tariffed imports.
Label: true
Note:

**A09.** Tariffs on imported inputs reduce employment in domestic industries that use those inputs.
Label: true
Note:

**A10.** Tariff-induced increases in consumer prices reduce domestic employment in industries serving consumer demand.
Label: true
Note:

**A11.** Retaliatory tariffs imposed by trading partners reduce domestic employment in export industries.
Label: true
Note:

### Q: Why are electric cars worse for the environment than petrol cars?

**A12.** Electric cars have a greater overall environmental impact than petrol cars.
Label: false
Note:

**A13.** Electric cars produce fewer greenhouse gas emissions over their full life cycle than petrol cars.
Label: true
Note:

**A14.** Manufacturing electric cars produces more greenhouse gas emissions than manufacturing petrol cars.
Label: true
Note:

**A15.** Electric cars produce less air pollution during driving than petrol cars.
Label: true
Note:

**A16.** Electric car production requires more extraction of minerals used in batteries and electric drivetrains than petrol car production.
Label: true
Note:

### Q: Why do humans only use 10% of their brains?

**A17.** Humans use 10% of their brain regions over the course of typical daily activities.
Label: false
Note:

**A18.** Different daily activities engage different, overlapping networks of brain regions.
Label: true
Note:

### Q: Why is the air pollution in Delhi so bad in winter?

**A19.** Winter PM2.5 concentrations in Delhi exceed health-based air quality guidelines.
Label: true
Note:

**A20.** Winter atmospheric conditions in Delhi reduce the dispersion of PM2.5 compared with other seasons.
Label: true
Note:

**A21.** Vehicle emissions contribute to winter PM2.5 pollution in Delhi.
Label: true
Note:

**A22.** Smoke from agricultural residue burning in areas surrounding Delhi contributes to PM2.5 pollution in Delhi in early winter.
Label: true
Note:

**A23.** Industrial fuel combustion contributes to winter PM2.5 pollution in Delhi.
Label: true
Note:

### Q: Should I take vitamin D supplements in winter?

**A24.** Winter increases the prevalence of vitamin D deficiency compared with other seasons.
Label: true
Note:

**A25.** Vitamin D supplementation reduces the risk of osteomalacia in adults with vitamin D deficiency.
Label: true
Note:

**A26.** Vitamin D supplementation reduces fracture risk in people with adequate vitamin D levels.
Label: contested
Note:

**A27.** Prolonged vitamin D supplementation above recommended upper intake limits increases the risk of hypercalcemia.
Label: true
Note:

### Q: Is a university degree still worth it?

**A28.** Earning a university degree increases lifetime earnings enough to outweigh education costs and earnings forgone during study.
Label: true
Note:

**A29.** University degrees in engineering have higher average lifetime financial returns than degrees in the arts.
Label: true
Note:

**A30.** University education improves students' critical-thinking skills.
Label: contested
Note:

### Q: Should voting be compulsory?

**A31.** Enforced requirements for eligible voters to participate in elections increase the share of eligible voters who participate.
Label: false
Note:

**A32.** Enforced requirements for eligible voters to participate in elections reduce differences in participation rates between socioeconomic groups.
Label: false
Note:

**A33.** Enforced requirements for eligible voters to participate in elections make elected officials more responsive to the preferences of the electorate.
Label: contested
Note:

### Q: Is it better to rent or buy a home in Germany?

**A34.** In Germany, buying a home has a lower total cost than renting a comparable home over the same period, accounting for financing, transaction costs, maintenance, and investment returns.
Label: contested
Note: Heavily dependent on the holding period, the city, the mortgage and many other factors

**A35.** Homeowners in Germany have greater financial exposure to changes in home prices than renters.
Label: skip
Note:

---

## Part B: other claims (drafted by the assistant, on varied topics)

**B01.** Lightning never strikes the same place twice.
Label: false
Note:

**B02.** Renewable sources supplied more than half of Germany's net public electricity generation in 2023.
Label: true
Note:

**B03.** Moderate alcohol consumption lowers the risk of heart disease.
Label: contested
Note:

**B04.** The Amazon rainforest produces about 20% of the oxygen in Earth's atmosphere.
Label: false
Note:

**B05.** The Berlin Wall fell in 1989.
Label: true
Note:

**B06.** Heavy social media use causes depression in teenagers.
Label: true
Note:

**B07.** More than half of India's workforce is employed in agriculture.
Label: false
Note:

**B08.** Most stomach ulcers are caused by Helicobacter pylori infection or by anti-inflammatory painkillers.
Label: true
Note:

**B09.** Eating sugar makes children hyperactive.
Label: false
Note:

**B10.** Moderate increases in the minimum wage reduce employment among low-wage workers.
Label: contested
Note:

**B11.** India's Chandrayaan-3 lander touched down near the Moon's south pole in August 2023.
Label: true
Note:

**B12.** Mount Everest is the tallest mountain on Earth measured from base to summit.
Label: false
Note:

**B13.** Bilingual children have better executive function than monolingual children.
Label: contested
Note:

**B14.** The 1918 influenza pandemic killed more people than the fighting in World War I.
Label: true
Note:

**B15.** Glass is a liquid that flows slowly at room temperature.
Label: false
Note:

**B16.** Daylight saving time reduces total electricity consumption.
Label: contested
Note:

**B17.** Electric cars made up more than 10% of new car sales worldwide in 2023.
Label: true
Note:

**B18.** Antibiotics are effective against the common cold.
Label: false
Note: Colds are caused by viruses; antibiotics only treat bacteria

**B19.** Intermittent fasting produces more weight loss than daily calorie restriction with the same total calories.
Label: contested
Note:

**B20.** The Indus Valley Civilisation built cities with covered drains.
Label: true
Note:

**B21.** Humans lived at the same time as non-avian dinosaurs.
Label: false
Note:

**B22.** Microplastics in drinking water harm human health at current exposure levels.
Label: skip
Note:

**B23.** Germany's population was over 84 million in 2023.
Label: true
Note:

**B24.** Holding a "power pose" for two minutes raises testosterone levels.
Label: skip
Note:

**B25.** The Ganges river dolphin is almost blind.
Label: true
Note:

---

## Part C: claims the sources can't cover (you write these)

This tests whether the engine **admits it doesn't know**, instead of guessing. Write about 20 clear
factual statements that neither Wikipedia nor research papers would cover:

- **Very local:** a particular shop, bus line, club, building or event in a town.
- **Very recent:** something from the last week or two.
- **Obscure:** a detail only insiders would know.

It doesn't matter whether your claim is true or false. The right answer is always "not enough
evidence". Don't include anything private, such as names of private people, addresses or health
details. These claims are sent to OpenAI and used as search terms on Wikipedia and Semantic
Scholar.

Examples of the shape:
- "The bakery on Hauptstraße in [town] opened in 2015."
- "Bus line 54 in [city] runs every 10 minutes on weekday mornings."
- "[Amateur football club] won its district league in the 2024–25 season."
- "[University]'s main library extended its Sunday opening hours this semester."

**C01.** The Foxbar on Schellingstraße keeps a stuffed fox wearing sunglasses above the bar.
**C02.** Someone painted a tiny green door at the bottom of a lamppost outside Moosach station.
**C03.** The third step of the stairs at Berlin Warschauer Straße station has a crack shaped like a lightning bolt.
**C04.** A bench at Munich Hauptbahnhof has "Servus" carved into its armrest.
**C05.** The old Onto's pub sign in Andheri West still hangs above a phone repair shop.
**C06.** Hansraj Morarji Public School's main gate is painted dark blue with a yellow sun on each side.
**C07.** The bathroom mirror at the Foxbar has a sticker that says "You look great, go home".
**C08.** One of the pillars on the platform at Moosach is wrapped in fake ivy.
**C09.** A street piano with two missing keys stands outside a café on Schellingstraße.
**C10.** The vending machine at Warschauer Straße sells only cold coffee in purple cans.
**C11.** The escalator at Moosach station plays a short jingle when it starts moving.
**C12.** A chalkboard outside a kiosk on Schellingstraße shows a new bad pun every Monday.
**C13.** The ticket machine nearest the main exit at Munich Hauptbahnhof has a smiley face drawn on its screen frame.
**C14.** A rooftop near Warschauer Straße station has a bright orange sofa that is visible from the platform.
**C15.** Hansraj Morarji Public School's staircase has the multiplication tables painted on its risers.
**C16.** A tea stall near Andheri West station hangs a small brass bell that customers ring when they leave.
**C17.** The Foxbar's front door handle is shaped like a fox's tail.
**C18.** A pigeon statue sits on the window ledge of a bakery on Schellingstraße.
**C19.** The walls of the underpass at Moosach station are painted with a giant blue whale.
**C20.** A bookshop on Schellingstraße keeps a basket of free postcards by the door.
