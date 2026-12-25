# 论文数字与结论核对清单

> 由 `scripts/v2/paper/claims.py` 生成，不要手改。正文每条带数字或依赖数据的结论都列在这里：数值从结果文件重新计算，再由 `scripts/v2/paper/check_manuscript.py` 逐条比对中英文正文。图和表由同一份数据表（`scripts/v2/paper/paper_data.py`）直接生成。
> 结果文件路径都在 `results_summary/` 下。
> `S4.4` 中跨年份、渗透深度模型和空气渗透三个模块的回放沿用了修复前的缓存；复查确认默认建筑模型没有变化，结果可以采用（PR #26 审查记录）。

共 56 条。

| 编号 | 位置 | 中文正文 | 英文正文 | 结果文件 |
|---|---|---|---|---|
| SUM-1 | Summary | 按损伤推出的季节性范围避免了这个问题，用电比固定状态少 20%--42%。 | Seasonal limits derived from damage avoided this and used 20%--42% less electricity than fixed conditions. | `S4.5/g3_results.json`<br>`S4.7/s47_static_baseline_audit.json` |
| SUM-2 | Summary | 在凉爽或干燥的城市，用电少 82%--87%。 | In cool or dry cities they used 82%--87% less. | `S4.5/g3_results.json`<br>`S4.7/s47_static_baseline_audit.json` |
| R1-1 | Results 1 | 它们的用电比固定设定值少 17%--70%。但是在三个湿热城市，无论采用哪一种，板面画和纸本都老化过快。 | They used 17%--70% less electricity than the fixed set point. In all three hot, humid cities, however, panel paintings and paper aged too fast under each of them. | `S4.5/g3_results.json` |
| R1-2 | Results 1 | 它们的预期化学寿命，板面画降到参照值的 0.45--0.62 倍，纸本降到 0.36--0.53 倍（表 S2）。 | Their expected chemical lifetime fell to 0.45--0.62 times the reference for panel paintings and to 0.36--0.53 times for paper (Table S2). | `S4.5/g3_results.json` |
| R1-3 | Results 1 | 按 A1 级控制时，三个城市的室温平均为 24--25 °C（表 S3） | Under class A1 they averaged 24--25 °C in these cities (Table S3) | `S5.3/room_conditions.json` |
| R1-4 | Results 1 | 霉变和木材应变都在限值以内，所以只检查这两种风险就会漏掉这个问题。 | Mould and wood strain stayed within their limits, so a check of these two risks alone would have missed the problem. | `S4.5/g3_results.json` |
| R1-5 | Results 1 | 在凉爽和干燥的城市，同样的标准满足全部损伤限值。固定设定值在各地都满足损伤限值，但用电最多。 | In the cool and dry cities the same standards met every damage limit. The fixed set point met the damage limits everywhere but used the most electricity. | `S4.5/g3_results.json` |
| R1-6 | Results 1 | 最佳的恒定设定值在新加坡比自由漂移少用电 13%--14%，在其他城市却多用 8%--119%，而且在湿热城市仍然让文物老化过快（表 S4）。 | The best constant set points used 13%--14% less electricity than drifting in Singapore but 8%--119% more elsewhere, and in the hot, humid cities they still let objects age too fast (Table S4). | `S4.1/matrix_results.json` |
| R1-7 | Results 1 | Kramer 算法在城市、建筑和等级的 48 种组合中，有 44 种比自由漂移用电更多（表 S5）。 | Kramer's algorithm used more electricity than drifting in 44 of 48 combinations of city, building and class (Table S5). | `S3.1/baseline_results.json` |
| R2-1 | Results 2 | 我们使用了来自奥地利、丹麦、阿根廷和哥伦比亚的博物馆和库房的 246 条记录 | We used 246 records from museums and stores in Austria, Denmark, Argentina and Colombia. | `S2.4/real_traces_summary.json` |
| R2-2 | Results 2 | 按中位数计算，板面画表层为 13%--36%，内部为 4%--11%。木雕与空气交换水分更快，表层为 51%--81%。 | The median share was 13%--36% at the surface of a panel painting and 4%--11% in its interior. A wooden sculpture exchanges moisture faster, and its surface took up 51%--81%. | `S2.4/real_traces_summary.json` |
| R2-3 | Results 2 | 在奥地利和丹麦的长期记录中，板面画内部仍然表现出空气波动的约九成。 | In the long records from Austria and Denmark, the interior of a panel painting still showed about nine-tenths of the variation in the air. | `S2.4/real_traces_summary.json` |
| R2-4 | Results 2 | 在维也纳的一间地下室，木雕的计算应变超过了屈服点 | In a basement in Vienna it exceeded the yield point for sculpture | `S2.4/real_traces_summary.json` |
| R3-1 | Results 3 | 存放板面画的房间闭馆后要保持在约 20 °C 以下，RH 则随季节保持在约 63%--69% 以下。 | rooms with panel paintings had to stay below about 20 °C after closing and, depending on the season, below about 63%--69% RH. | `S4.7/s47_static_baseline_audit.json` |
| R3-2 | Results 3 | 板面画和纸本的静态范围比固定设定值少用电 82%--87%（图 4 和表 1） | static limits for panel paintings and paper used 82%--87% less electricity than the fixed set point (Figure 4 and Table 1). | `S4.5/g3_results.json` |
| R3-3 | Results 3 | 比放宽的标准少用 57%--74%。 | They used 57%--74% less than the relaxed air standards. | `S4.5/g3_results.json` |
| R3-4 | Results 3 | 这些限值大多落在我们搜索范围的边界上，即 10--30 °C 和 15%--75% RH（表 S7）。 | Most of these limits lay at the edge of the range we searched, 10--30 °C and 15%--75% RH (Table S7). | `S4.1/matrix_results.json` |
| R3-5 | Results 3 | 静态范围达到了所有放宽标准都没有达到的老化限值，用电比固定设定值少 20%--42%。 | static limits met the ageing limit that every relaxed standard failed. They used 20%--42% less electricity than the fixed set point. | `S4.7/s47_static_baseline_audit.json` |
| R3-6 | Results 3 | 与放宽的标准相比，结果有好有坏：在广州少用 17%，在新加坡多用 2.5%。 | Against the relaxed standards the result was mixed, from 17% less in Guangzhou to 2.5% more in Singapore. | `S4.5/g3_results.json`<br>`S4.7/s47_static_baseline_audit.json` |
| R3-7 | Results 3 | 在放宽的标准下，这部分再热占用电的 21%--31%。 | This reheat took 21%--31% of the electricity under the relaxed standards. | `S4.5/g3_results.json` |
| R3-8 | Results 3 | 静态范围让房间比 A1 级低约 3--5 °C，而 RH 相近（图 S1 和表 S3）。 | Static limits kept the rooms about 3--5 °C cooler than class A1 at a similar RH (Figure S1 and Table S3). | `S5.3/room_conditions.json` |
| R3-9 | Results 3 | 这样，正常制冷就能带走大部分水分，再热降到 1%--2%。 | Normal cooling then removed most of the moisture, and reheat fell to 1%--2%. | `S4.7/s47_static_baseline_audit.json` |
| R3-10 | Results 3 | 如果不计过冷和再热，静态范围的用电会比放宽的标准多 24%--70%（表 S8）。 | Without over-cooling and reheat, static limits would use 24%--70% more electricity than the relaxed standards (Table S8). | `S4.5/g3_results.json`<br>`S4.7/s47_static_baseline_audit.json` |
| R3-11 | Results 3 | 与固定设定值相比，木雕和混合藏品的静态范围在凉爽和干燥的城市少用电 70%--79%，在湿热城市少用 20%--40%。 | Static limits for wooden sculpture and mixed collections used 70%--79% less electricity than the fixed set point in the cool and dry cities and 20%--40% less in the hot, humid ones. | `S4.6/s46_future_climate_results.json` |
| R3-12 | Results 3 | 为青铜把空气保持在 42% RH 以下，在湿热城市比固定设定值多用电 16%--19%，而固定设定值本身也保护不了青铜。 | Keeping the air below 42% RH for bronze used 16%--19% more electricity than the fixed set point in the hot, humid cities, and the fixed set point itself would not protect bronze. | `S5.3/room_conditions.json` |
| R4-1 | Results 4 | 预见控制在湿热城市又省了 2%--18%（图 5A 和表 S10）。在城市、建筑和藏品的 18 种组合中，有 15 种至少节省 5%。 | foresight saved a further 2%--18% in the hot, humid cities (Figure 5A and Table S10). The saving was at least 5% in 15 of 18 combinations of city, building and collection. | `S4.7/s47_static_baseline_audit.json` |
| R4-2 | Results 4 | 在阿姆斯特丹、芝加哥和戈尔登的现代建筑中，节省为零。 | In the modern building in Amsterdam, Chicago and Golden it was zero. | `S4.5/g3_results.json` |
| R4-3 | Results 4 | 预报控制的用电比静态范围少 2%--11%（图 5B 和表 2）。训练出的 30 个控制器都把损伤和舒适度保持在限值以内。 | Forecast-based control used 2%--11% less electricity than static limits (Figure 5B and Table 2). All 30 trained controllers kept damage and comfort within limits. | `S4.7/s47_static_baseline_audit.json` |
| R4-4 | Results 4 | 平均来看，它们实现了预见控制所节省电量的 54%（95% 置信区间 [CI] 49%--59%），但在新加坡只有 19% 和 30%。 | On average they achieved 54% of the foresight saving (95% confidence interval [CI] 49%--59%), but only 19% and 30% in Singapore. | `S4.7/s47_static_baseline_audit.json` |
| R4-5 | Results 4 | 如果以现有最好的预见方案为基准，平均值为 51%；如果不计再热，则为 40%（表 S11）。 | The average is 51% if the best available foresight plan is the benchmark, and 40% if reheat is ignored (Table S11). | `S4.7/s47_static_baseline_audit.json` |
| R4-6 | Results 4 | 换到广州和坦帕的近年气象，同一批控制器不经重新训练就实现了 69%（95% CI 57%--80%）。 | On recent weather in Guangzhou and Tampa, the same controllers achieved 69% (95% CI 57%--80%) without retraining. | `S4.7/s47_static_baseline_audit.json` |
| R4-7 | Results 4 | 安全强化学习靠反复试错来学习，用电比静态范围多 1%--5%。 | Safe reinforcement learning, which learns by trial and error, used 1%--5% more electricity than static limits. | `S4.7/s47_static_baseline_audit.json` |
| R4-8 | Results 4 | 在不计再热的比较中，预见控制对板面画仍节省 11%--26%，对纸本节省 8%--18%。在阿姆斯特丹重复的测试中，节省从未超过 0.2%。 | Foresight still saved 11%--26% for panel paintings and 8%--18% for paper, compared before reheat. In the tests repeated in Amsterdam, it never exceeded 0.2%. | `S4.4/sensitivity_results.json` |
| R4-9 | Results 4 | 在设计气象下，预见方案在六个城市都为它们节省了 5%--31%（表 S9）。 | Foresight plans saved 5%--31% for them in all six cities under the design weather (Table S9). | `S4.5/g3_results.json` |
| R4-10 | Results 4 | 把木雕的方案放到近年气象下回放时，每一个都突破了某项损伤或舒适限值。 | each sculpture plan broke a damage or comfort limit when we replayed it on recent weather. | `S4.5/g3_results.json` |
| R5-1 | Results 5 | 在坦帕，与静态范围相比，控制器的峰段用电对板面画减少 42%，对纸本减少 29%，电费分别下降 14% 和 6%。 | In Tampa, the controllers used 42% less on-peak electricity than static limits for panel paintings and 29% less for paper, and the bills fell by 14% and 6%. | `S4.3b/flexibility_reheat_results.json` |
| R5-2 | Results 5 | 在广州，电费分别下降 17% 和 18%，但总用电增加了 4%--5%。 | In Guangzhou the bills fell by 17% and 18%, although total electricity rose by 4%--5%. | `S4.3b/flexibility_reheat_results.json` |
| R5-3 | Results 5 | 广州板面画的结果在各次训练之间差别很大（95% CI 2%--32%）。 | The Guangzhou result for panel paintings varied widely between training runs (95% CI 2%--32%). | `S4.3b/flexibility_reheat_results.json` |
| R5-4 | Results 5 | 只有按这种电价训练的控制器能让两类藏品的电费都下降，降幅为 8% 和 6%。 | only controllers trained on that tariff lowered the bill for both collections, by 8% and 6%. | `S4.3b/flexibility_reheat_results.json` |
| R5-5 | Results 5 | 按电网逐时碳排放训练，板面画的排放减少 13%，而只按用电训练时减少 12%。 | Training on hourly grid emissions cut them by 13% for panel paintings, compared with 12% after training on electricity alone. | `S4.3b/flexibility_reheat_results.json` |
| R6-1 | Results 6 | 预见方案的用电比静态范围多 18%--36%，预报控制多 31%--52%（图 7A 和表 S14）。把预见方案与静态范围混合，最多只能挽回 0.2%。 | the foresight plans used 18%--36% more electricity than static limits, and forecast-based control used 31%--52% more (Figure 7A and Table S14). Blending the foresight plan with static limits recovered at most 0.2%. | `S4.5b/s45b_coolreheat_results.json` |
| R6-1b | Results 6 | 纸本的动态方案同样比静态范围更费电（表 S15）。 | The dynamic plans for paper also used more electricity than static limits (Table S15). | `S4.5b/s45b_coolreheat_results.json`<br>`S4.5c/s45c_heating_floor_results.json` |
| R6-2 | Results 6 | 对板面画，在同样的机组上，静态范围比固定设定值少用电 42%--49%。 | For panel paintings they used 42%--49% less electricity than the fixed set point on the same units. | `S4.5b/s45b_coolreheat_results.json` |
| R6-3 | Results 6 | 把这个供暖下限提高到 17 °C，霉变就保持在限值以内，用电变化为 $-$2% 到 $+$3%（图 7C 和表 S15）。 | Raising this heating limit to 17 °C kept mould within its limit and changed electricity by $-$2% to $+$3% (Figure 7C and Table S15). | `S4.5c/s45c_heating_floor_results.json` |
| R6-4 | Results 6 | 无论在设计气象还是近年气象下，都比固定设定值节省 39%--55%。 | The saving over the fixed set point was 39%--55%, on both design and recent weather. | `S4.5c/s45c_heating_floor_results.json` |
| R7-1 | Results 7 | 在近年气象下，城市和藏品的 24 种组合中有 11 种超过了某项损伤限值；到 2050 年，两种路径下 24 种中都有 16 种超限（表 S16）。 | On recent weather, 11 of 24 combinations of city and collection exceeded a damage limit, and in 2050 16 of 24 did so under both pathways (Table S16). | `S4.4/sensitivity_results.json`<br>`S4.6/s46_future_climate_results.json` |
| R7-2 | Results 7 | 到 2050 年，广州和坦帕的文物老化过快，而凉爽和干燥城市的木材应变过大。为新加坡设定的范围全部有效。 | By 2050, objects aged too fast in Guangzhou and Tampa, whereas wood strain was too high in the cool and dry cities. All limits set for Singapore held. | `S4.6/s46_future_climate_results.json` |
| R7-3 | Results 7 | 对板面画和纸本，重设对用电的影响最多约 3%。 | For panel paintings and paper, resetting changed electricity use by about 3% at most. | `S4.6/s46_future_climate_results.json` |
| R7-4 | Results 7 | 重设范围以后，这两类藏品的用电在湿热城市上升 7%--18%，在其他城市上升 2%--8%（表 S17）。 | with reset limits, electricity use for these two collections rose by 7%--18% in the hot, humid cities and by 2%--8% elsewhere (Table S17). | `S4.6/s46_future_climate_results.json` |
| R7-5 | Results 7 | 不经重新训练，60 个控制器中有 58 个在 2050 年仍保持在限值以内；而在同样的 12 种情况中，不作改动的静态范围有 8 种失效。 | Without retraining, 58 of 60 controllers stayed within limits in 2050, whereas the unchanged static limits failed in 8 of the same 12 cases. | `S4.6/s46_future_climate_results.json` |
| D-1 | Discussion | 我们对阿姆斯特丹算出的节能幅度与已发表的模拟结果相差不超过约 8 个百分点（表 S18） | our simulated savings for Amsterdam agree with published simulations to within about 8 percentage points (Table S18) | `S3.1/baseline_results.json` |
| D-2 | Discussion | 预报控制在广州和坦帕能再省 6%--11%，在新加坡只有约 2%。 | forecast-based control can add 6%--11% in Guangzhou and Tampa but only about 2% in Singapore. | `S4.7/s47_static_baseline_audit.json` |
| D-3 | Limitations | 如果把各项限值收紧 20%（例如老化限值提高到 0.90），坦帕静态范围的用电会增加 21%。 | Limits made 20% stricter, for example 0.90 for ageing, would raise the electricity use of static limits in Tampa by 21%. | `S4.4/sensitivity_results.json` |
| M-1 | STAR Methods | 模型通过了 27 项测试中的 27 项，这些测试采用别的城市和设定值（图 S3）。 | The model then passed 27 of 27 tests with other cities and set points (Figure S3). | `S1.3/validation_metrics.json` |
| M-2 | STAR Methods | 这次复核在 18 种情况中降低了 8 种的静态范围用电。 | This audit lowered the electricity use of static limits in 8 of 18 cases. | `S4.7/s47_static_baseline_audit.json` |
| M-3 | STAR Methods | 麦德林有三条断续的记录没有采用，因此从 249 条中得到 246 条。 | Three intermittent records from Medellín were left out, which gives 246 of 249 records. | `S2.4/real_traces_summary.json` |
