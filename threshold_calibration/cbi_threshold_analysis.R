# ==============================================================================
# 1. ANALYSIS CONTROLLER (Toggle Switch & Paths)
# ==============================================================================
# Options: "GLOBAL" or "STRATIFIED"
RUN_MODE <- "GLOBAL" 
# RUN_MODE <- "STRATIFIED" 

# Base Workspace Paths
DATA_DIR        <- "C:/Users/semue/Documents/CFRI_PROJECTS/COLORADO_FIRE/2_data/cbi"
BASE_OUTPUT_DIR <- "C:/Users/semue/Documents/CFRI_PROJECTS/COLORADO_FIRE/3_code/COLORADO_FIRE/threshold_calibration/OUTPUT"

# Create a dedicated, timestamped folder for THIS run to keep OUTPUT clean
RUN_TIMESTAMP <- format(Sys.time(), "%Y%m%d_%H%M%S")
RUN_OUTPUT_DIR <- file.path(BASE_OUTPUT_DIR, paste0("RUN_", RUN_MODE, "_", RUN_TIMESTAMP))

if (!dir.exists(RUN_OUTPUT_DIR)) dir.create(RUN_OUTPUT_DIR, recursive = TRUE)

# Severity indices
indices <- c("dnbr", "dnbr_off", "rbr", "rbr_off", "rdnbr", "rdnbr_off")


# ==============================================================================
# 2. USER-DEFINED FILTERS
# ==============================================================================
# GLOBAL MODE FILTERS:
FILTER_PHYS   <- NULL 
FILTER_STATE  <- c("Arizona", "Colorado", "Idaho", "Montana", "Nevada", "New Mexico", "Utah", "Wyoming") 
FILTER_FIRES  <- NULL 
FILTER_FOREST <- NULL 
FILTER_FRG    <- 1    

# STRATIFIED MODE FILTERS:
TARGET_FOREST_TYPES <- "Ponderosa Pine|Lodgepole|Douglas-fir|Juniper Woodland|Spruce-Fir"


# ==============================================================================
# 3. LOAD PACKAGES & DATA SETUP
# ==============================================================================
if (!require("pacman")) install.packages("pacman")
pacman::p_load(tidyverse, dplyr, caret, ggpubr, broom)

# Load CSVs from your local data folder
cbi_data <- read.csv(file.path(DATA_DIR, 'cbi_plots.csv')) %>% as_tibble()
evt_csv  <- read.csv(file.path(DATA_DIR, 'LF20_EVT_220.csv'))
bps_csv  <- read.csv(file.path(DATA_DIR, 'LF20_BPS_220.csv'))

# Join vegetation attribute data
cbi_data <- cbi_data %>%
  mutate(EVT_Clean = as.integer(floor(EVT))) %>%
  inner_join(evt_csv, by = c("EVT_Clean" = "VALUE"))

# CBI classification schemes
cbi_data <- cbi_data %>%
  mutate(
    CBI_4 = case_when(
      Cbi < 0.5               ~ "Unburned",
      Cbi >= 0.5 & Cbi < 1.5  ~ "Low",
      Cbi >= 1.5 & Cbi < 2.25 ~ "Moderate",
      Cbi >= 2.25             ~ "High",
      TRUE                    ~ NA_character_
    ),
    CBI_3 = case_when(
      Cbi < 1.25              ~ "Unburned/Low",
      Cbi >= 1.25 & Cbi < 2.25~ "Moderate",
      Cbi >= 2.25             ~ "High",
      TRUE                    ~ NA_character_
    ),
    CBI_high = case_when(
      Cbi < 2.25              ~ "low/mod",
      Cbi >= 2.25             ~ "high",
      TRUE                    ~ NA_character_
    )
  )


# ==============================================================================
# 4. ENVIRONMENT FILTERING
# ==============================================================================
if (RUN_MODE == "GLOBAL") {
  
  filtered_data <- cbi_data
  
  if (!is.null(FILTER_PHYS)) {
    filtered_data <- filtered_data %>% filter(EVT_PHYS %in% FILTER_PHYS)
  }
  if (!is.null(FILTER_STATE)) {
    filtered_data <- filtered_data %>% filter(STATE %in% FILTER_STATE)
  }
  if (!is.null(FILTER_FIRES)) {
    filtered_data <- filtered_data %>% filter(FireName %in% FILTER_FIRES)
  }
  if (!is.null(FILTER_FOREST)) {
    filtered_data <- filtered_data %>% 
      filter(stringr::str_detect(EVT_GP_N, stringr::regex(FILTER_FOREST, ignore_case = TRUE)))
  }
  if (!is.null(FILTER_FRG)) {
    filtered_data <- filtered_data %>% filter(FRG %in% FILTER_FRG)
  }
  
  data_list <- list("GLOBAL_ALL" = filtered_data)
  
} else if (RUN_MODE == "STRATIFIED") {
  
  filtered_data <- cbi_data %>%
    filter(stringr::str_detect(EVT_GP_N, stringr::regex(TARGET_FOREST_TYPES, ignore_case = TRUE)))
  
  data_list <- split(filtered_data, filtered_data$EVT_GP_N)
}


# ==============================================================================
# 5. ANALYSIS RUNNER & MODELING
# ==============================================================================
master_summary <- list()

schemes <- list(
  "CBI_4"    = list(breaks = c(0.5, 1.5, 2.25), levels = c("Unburned", "Low", "Moderate", "High")),
  "CBI_3"    = list(breaks = c(1.25, 2.25),       levels = c("Unburned/Low", "Moderate", "High")),
  "CBI_high" = list(breaks = c(2.25),             levels = c("low/mod", "high"))
)

for (forest_name in names(data_list)) {
  
  current_sub_df <- data_list[[forest_name]]
  if (nrow(current_sub_df) < 15) next
  
  for (s in indices) {
    
    # Prepare dynamic data
    loop_df <- current_sub_df %>% 
      rename(sev_index = !!sym(s)) %>% 
      filter(!is.na(sev_index))
    
    if (nrow(loop_df) < 10) next
    
    # Regression model
    mod <- lm(sev_index ~ poly(Cbi, 2, raw = TRUE), data = loop_df)
    base_stats <- glance(mod)
    
    # Evaluate each classification scheme
    for (scheme_name in names(schemes)) {
      cfg <- schemes[[scheme_name]]
      
      # Calculate Thresholds
      thresh_cbi <- data.frame(Cbi = cfg$breaks)
      vals <- predict(mod, thresh_cbi)
      
      # Classify predicted values
      loop_df_classified <- loop_df %>%
        mutate(predicted_sev = case_when(
          scheme_name == "CBI_4" & sev_index < vals[1] ~ "Unburned",
          scheme_name == "CBI_4" & sev_index >= vals[1] & sev_index < vals[2] ~ "Low",
          scheme_name == "CBI_4" & sev_index >= vals[2] & sev_index < vals[3] ~ "Moderate",
          scheme_name == "CBI_4" & sev_index >= vals[3] ~ "High",
          
          scheme_name == "CBI_3" & sev_index < vals[1] ~ "Unburned/Low",
          scheme_name == "CBI_3" & sev_index >= vals[1] & sev_index < vals[2] ~ "Moderate",
          scheme_name == "CBI_3" & sev_index >= vals[2] ~ "High",
          
          scheme_name == "CBI_high" & sev_index < vals[1] ~ "low/mod",
          scheme_name == "CBI_high" & sev_index >= vals[1] ~ "high",
          
          TRUE ~ NA_character_
        ))
      
      # Confusion Matrix
      conf_mat <- confusionMatrix(
        factor(loop_df_classified$predicted_sev, levels = cfg$levels), 
        factor(loop_df_classified[[scheme_name]], levels = cfg$levels)
      )
      
      # Format threshold string
      threshold_string <- case_when(
        scheme_name == "CBI_4" ~ paste0(
          "Unburned < ", round(vals[1], 0),
          " | Low >= ",  round(vals[1], 0), 
          " | Mod >= ",  round(vals[2], 0), 
          " | High >= ", round(vals[3], 0)
        ),
        scheme_name == "CBI_3" ~ paste0(
          "Low/Unburned < ", round(vals[1], 0),
          " | Mod >= ",      round(vals[1], 0), 
          " | High >= ",     round(vals[2], 0)
        ),
        scheme_name == "CBI_high" ~ paste0("High >= ", round(vals[1], 0)),
        TRUE ~ NA_character_
      )
      
      # Combine statistics
      stats_combined <- base_stats %>% 
        mutate(
          forest_type    = forest_name,
          index          = s,
          classification = scheme_name,
          n_plots        = nrow(loop_df),
          Accuracy       = conf_mat$overall['Accuracy'],
          Kappa          = conf_mat$overall['Kappa'],
          thresholds     = threshold_string,
          p_val_clean    = if_else(p.value < 0.0001, "< 0.0001", as.character(round(p.value, 4)))
        ) %>% 
        select(forest_type, index, classification, n_plots, r.squared, Accuracy, Kappa, p_val_clean, AIC, thresholds)
      
      storage_key <- paste0(forest_name, "_", s, "_", scheme_name)
      master_summary[[storage_key]] <- stats_combined
      
      # Save accuracy text file into the run folder
      safe_forest_name <- gsub("[^[:alnum:]]", "_", forest_name)
      txt_filename <- paste0(safe_forest_name, "_", s, "_", scheme_name, "_accuracy.txt")
      capture.output(conf_mat, file = file.path(RUN_OUTPUT_DIR, txt_filename))
    }
    
    # Plotting Regression
    reg_plot <- ggplot(loop_df, aes(x = Cbi, y = sev_index)) +
      geom_point(alpha = 0.4, color = "gray30") +
      stat_smooth(method = "lm", formula = y ~ poly(x, 2), color = "firebrick") +
      stat_regline_equation(label.y = max(loop_df$sev_index, na.rm = TRUE) * 0.9) +
      geom_vline(xintercept = 2.25, linetype = "dashed") +
      labs(title = paste("Regression:", s, "(", forest_name, ")"), y = s, x = "Field CBI") +
      theme_minimal() +
      theme(text = element_text(family = "serif"))
    
    # Save plot into the run folder
    safe_forest_name <- gsub("[^[:alnum:]]", "_", forest_name)
    plot_filename <- paste0("Plot_", safe_forest_name, "_", s, ".png")
    ggsave(file.path(RUN_OUTPUT_DIR, plot_filename), reg_plot, width = 6, height = 5)
  }
}


# ==============================================================================
# 6. FINAL SUMMARY TABLE OUTPUT
# ==============================================================================
final_table <- bind_rows(master_summary) %>%
  mutate(
    run_timestamp = RUN_TIMESTAMP,
    run_mode      = RUN_MODE,
    filter_state  = paste(FILTER_STATE, collapse = "; "),
    filter_frg    = paste(FILTER_FRG, collapse = "; ")
  ) %>%
  select(run_timestamp, run_mode, filter_state, filter_frg, everything()) %>%
  arrange(forest_type, index, classification)

View(final_table)

# Save main comparison table inside the run folder
csv_filename <- paste0("Model_Comparison_", RUN_MODE, ".csv")
write.csv(final_table, file.path(RUN_OUTPUT_DIR, csv_filename), row.names = FALSE)

cat("Finished! All plots, text reports, and CSVs saved in:\n", RUN_OUTPUT_DIR, "\n")