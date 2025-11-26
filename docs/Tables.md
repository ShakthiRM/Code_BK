| Column Name                   | Data Type         | Description                                                                                                                   |
|-------------------------------|-------------------|-------------------------------------------------------------------------------------------------------------------------------|
| TaskID                        | int               | Task ID for Create/Optimize                                                                                                   |
| TileName                      | nvarchar(200)     | Create/Optimize                                                                                                               |
| Task                          | nvarchar(200)     | Name of the Task                                                                                                              |
| Prompt                        | nvarchar(max)     | Prompt used for the Task                                                                                                      |
| Prompt_HTML                   | nvarchar(max)     | HTML Format of the Prompt. Used when front-end formatting changes are required; Prompt will be in HTML format.                |
| TimeDate                      | datetime          | TimeDate when the prompt is added                                                                                             |
| Order                         | tinyint           | Order of the Task to be displayed in the application                                                                          |
| ID                            | int               | Unique ID                                                                                                                     |
| Group                         | varchar(30)       | To which group each task belongs to                                                                                           |
| Task_Critical_Instructions    | varchar(max)      | Critical instructions to be followed for each task                                                                            |
